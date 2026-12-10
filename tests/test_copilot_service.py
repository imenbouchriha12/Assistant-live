import asyncio

import pytest

from core.exceptions import ValidationError
from database.connection import Database
from database.repositories import (
    MessageRepository,
    SessionRepository,
    TranscriptRepository,
)
from models.entities import KnowledgeEntry, RetrievedChunk
from services.copilot_service import CopilotService
from services.qa_memory_service import QAMatch
from transcription.models import TranscriptSegment, TranscriptionResult


class FakeAI:
    def __init__(self) -> None:
        self.last_answer_kwargs = None

    async def answer_question(self, **kwargs):
        self.last_answer_kwargs = kwargs
        on_delta = kwargs.get("on_delta")
        if on_delta is not None:
            for piece in ("A grounded ", "answer."):
                on_delta(piece)
        return "A grounded answer."

    async def summarize(self, transcript, language="en"):
        return f"Summary ({language})"

    async def followups(self, transcript, language="en"):
        return f"Follow-ups ({language})"


class FakeKnowledge:
    def __init__(self, chunks=None, fail=False, exact: KnowledgeEntry | None = None) -> None:
        self._chunks = chunks or []
        self._fail = fail
        self._exact = exact

    def search(self, query, limit=None):
        if self._fail:
            raise RuntimeError("vector store offline")
        return list(self._chunks)

    def find_saved_answer(self, query):
        return self._exact


class FakeMemory:
    def __init__(self) -> None:
        self.candidate: QAMatch | None = None
        self.threshold = 0.78

    def probe(self, question):
        return self.candidate

    def is_confident(self, candidate):
        return candidate is not None and candidate.confidence >= self.threshold


class FakeTranscription:
    async def transcribe_file(self, audio_path, language=None):
        return TranscriptionResult(
            text="Transcribed question. How do you measure impact?",
            language="en",
            duration=4.0,
            segments=[
                TranscriptSegment(
                    text="Transcribed question.", start=0.0, end=1.5, speaker=0
                ),
                TranscriptSegment(
                    text="How do you measure impact?", start=1.6, end=4.0, speaker=1
                ),
            ],
        )


@pytest.fixture()
def copilot(tmp_path):
    db = Database(tmp_path / "copilot.db")
    db.initialize()
    sessions = SessionRepository(db)
    messages = MessageRepository(db)
    transcripts = TranscriptRepository(db)
    ai = FakeAI()
    memory = FakeMemory()
    knowledge = FakeKnowledge(
        [
            RetrievedChunk(
                document_id="doc-1",
                filename="cv.txt",
                text="Eight years with FastAPI.",
                score=0.92,
            )
        ]
    )
    service = CopilotService(
        sessions=sessions,
        messages=messages,
        transcripts=transcripts,
        ai=ai,
        knowledge=knowledge,
        transcription=FakeTranscription(),
        memory=memory,
    )
    yield service, sessions, messages, transcripts, ai, knowledge, memory
    db.close_all()


def test_ask_persists_messages_and_autotitles(copilot):
    service, sessions, messages, _transcripts, ai, _knowledge, _memory = copilot
    session = service.create_session("fr")

    answer = asyncio.run(service.ask(session.id, "Tell me about your FastAPI work.", "fr"))

    assert answer.content == "A grounded answer."
    assert answer.meta["sources"] == ["cv.txt"]
    assert answer.meta["needs_confirmation"] is False
    stored = messages.list_for_session(session.id)
    assert [m.role for m in stored] == ["user", "assistant"]
    assert sessions.get(session.id).title.startswith("Tell me about your FastAPI work")
    assert ai.last_answer_kwargs["language"] == "fr"
    assert ai.last_answer_kwargs["context"][0].filename == "cv.txt"


def test_exact_saved_answer_is_prepended_to_context(copilot):
    service, _sessions, _messages, _transcripts, ai, knowledge, _memory = copilot
    knowledge._exact = KnowledgeEntry(
        id="saved-1",
        category="hr_questions",
        title="Tell me about yourself.",
        content="Python engineer with eight years of experience.",
        kind="qa",
        source_type="manual",
        source_name="Tell me about yourself.",
    )
    session = service.create_session("en")

    asyncio.run(service.ask(session.id, "Tell me about yourself.", "en"))

    context = ai.last_answer_kwargs["context"]
    assert context[0].entry_id == "saved-1"
    assert context[0].kind == "qa"
    assert "Question: Tell me about yourself." in context[0].text
    assert "Answer: Python engineer" in context[0].text


def test_confident_match_returns_saved_answer_without_calling_ai(copilot):
    service, _sessions, messages, _transcripts, ai, _knowledge, memory = copilot
    entry = KnowledgeEntry(
        id="saved-1",
        category="hr_questions",
        title="Présentez-vous.",
        content="Je suis ingénieur logiciel avec huit ans d'expérience.",
        kind="qa",
        source_type="manual",
        source_name="Présentez-vous.",
        alternative_questions=["Can you introduce yourself?"],
        language="fr",
    )
    memory.candidate = QAMatch(
        entry=entry,
        confidence=0.93,
        matched_question="Can you introduce yourself?",
        language="en",
        exact=True,
    )
    session = service.create_session("en")
    deltas: list[str] = []

    answer = asyncio.run(
        service.ask_stream(session.id, "Can you introduce yourself?", "en", deltas.append)
    )

    assert answer.content == entry.content
    assert answer.meta["answer_source"] == "saved_qa"
    assert answer.meta["match_confidence"] == 0.93
    assert answer.meta["matched_question"] == "Can you introduce yourself?"
    assert answer.meta["needs_confirmation"] is False
    assert ai.last_answer_kwargs is None
    assert "".join(deltas) == entry.content
    assert messages.count_for_session(session.id) == 2


def test_low_confidence_match_falls_back_to_grounded_answer(copilot):
    service, _sessions, _messages, _transcripts, ai, _knowledge, memory = copilot
    entry = KnowledgeEntry(
        id="saved-1",
        category="hr_questions",
        title="Tell me about yourself.",
        content="Python engineer with eight years of experience.",
        kind="qa",
        source_type="manual",
        source_name="Tell me about yourself.",
    )
    memory.candidate = QAMatch(
        entry=entry,
        confidence=0.55,
        matched_question="Tell me about yourself.",
        language="en",
    )
    session = service.create_session("en")

    answer = asyncio.run(service.ask(session.id, "Tell me a little about yourself.", "en"))

    assert ai.last_answer_kwargs is not None
    assert ai.last_answer_kwargs["context"][0].entry_id == entry.id
    assert answer.content == "A grounded answer."
    assert answer.meta["answer_source"] == "cv"
    assert answer.meta["match_confidence"] == 0.55
    assert answer.meta["matched_question"] == "Tell me about yourself."


def test_ask_stream_emits_deltas(copilot):
    service, _sessions, messages, _transcripts, ai, _knowledge, _memory = copilot
    session = service.create_session("en")
    deltas: list[str] = []

    answer = asyncio.run(
        service.ask_stream(session.id, "What is async I/O?", "en", deltas.append)
    )

    assert "".join(deltas) == answer.content
    assert answer.content == "A grounded answer."
    assert ai.last_answer_kwargs["on_delta"] is not None
    assert messages.count_for_session(session.id) == 2


def test_ask_rejects_empty_question(copilot):
    service, _sessions, _messages, _transcripts, _ai, _knowledge, _memory = copilot
    session = service.create_session("en")
    with pytest.raises(ValidationError):
        asyncio.run(service.ask(session.id, "   "))


def test_retrieval_failure_still_answers(copilot):
    service, _sessions, messages, _transcripts, _ai, knowledge, _memory = copilot
    knowledge._fail = True
    session = service.create_session("en")

    answer = asyncio.run(service.ask(session.id, "What is async I/O?", "en"))

    assert answer.meta["sources"] == []
    assert answer.meta["needs_confirmation"] is True
    assert messages.count_for_session(session.id) == 2


def test_empty_context_requires_confirmation(copilot):
    service, _sessions, _messages, _transcripts, _ai, knowledge, _memory = copilot
    knowledge._chunks = []
    session = service.create_session("en")

    answer = asyncio.run(service.ask(session.id, "What is your current salary?", "en"))

    assert answer.meta["sources"] == []
    assert answer.meta["needs_confirmation"] is True


def test_auto_answer_uses_latest_transcript(copilot):
    service, _sessions, messages, transcripts, _ai, _knowledge, _memory = copilot
    session = service.create_session("en")
    transcripts.add(session.id, "First question")
    transcripts.add(session.id, "How do you measure impact?")

    answer = asyncio.run(service.auto_answer(session.id))

    assert answer is not None
    stored = messages.list_for_session(session.id)
    assert stored[0].role == "user"
    assert stored[0].meta["auto"] is True
    assert "measure impact" in stored[0].content


def test_auto_answers_do_not_reuse_previous_answers_as_history(copilot):
    service, _sessions, _messages, _transcripts, ai, _knowledge, _memory = copilot
    session = service.create_session("en")

    asyncio.run(service.auto_answer(session.id, question="Tell me about yourself."))
    asyncio.run(
        service.auto_answer(
            session.id, question="How do you measure impact?"
        )
    )

    assert ai.last_answer_kwargs["question"] == "How do you measure impact?"
    assert ai.last_answer_kwargs["history"] is None


def test_transcribe_file_persists_speaker_segments(copilot, tmp_path):
    service, _sessions, _messages, transcripts, _ai, _knowledge, _memory = copilot
    session = service.create_session("en")
    audio = tmp_path / "clip.wav"
    audio.write_bytes(b"RIFF...")

    stored = asyncio.run(service.transcribe_file(session.id, audio))

    assert [item.text for item in stored] == [
        "Transcribed question.",
        "How do you measure impact?",
    ]
    assert [item.speaker for item in stored] == [0, 1]
    assert len(transcripts.list_for_session(session.id)) == 2


def test_add_transcript_keeps_speaker(copilot):
    service, _sessions, _messages, _transcripts, _ai, _knowledge, _memory = copilot
    session = service.create_session("en")

    stored = service.add_transcript(session.id, "Hello from speaker two", speaker=2)

    assert stored.speaker == 2
    assert stored.source == "microphone"


def test_summarize_requires_transcript_then_persists(copilot):
    service, _sessions, messages, transcripts, _ai, _knowledge, _memory = copilot
    session = service.create_session("fr")

    with pytest.raises(ValidationError):
        asyncio.run(service.summarize(session.id, "fr"))

    transcripts.add(session.id, "Interviewer: walk me through your last migration.")
    message = asyncio.run(service.summarize(session.id, "fr", label="Résumer"))

    assert message.meta["task"] == "summary"
    assert message.content == "Summary (fr)"
    assert [m.role for m in messages.list_for_session(session.id)] == ["user", "assistant"]
