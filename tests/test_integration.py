"""End-to-end service integration: documents, persistence, Grok, STT, Q&A."""

from __future__ import annotations

import asyncio
import json
import math
import struct
import wave
from pathlib import Path

import httpx
import pytest

from database.connection import Database
from database.repositories import (
    DocumentRepository,
    KnowledgeEntryRepository,
    MessageRepository,
    SessionRepository,
    SimulationRepository,
    TranscriptRepository,
)
from models.enums import MessageRole
from services.container import ServiceContainer
from transcription.question_detector import detect_question, is_complete_question

QUESTION = "Walk me through the most technically demanding backend project you led."
GENERATED_ANSWER = (
    "I would structure the API around clear domain boundaries and document every "
    "contract before implementation."
)
EVALUATION = {
    "relevance": 86,
    "clarity": 79,
    "technical_accuracy": 83,
    "communication": 88,
    "feedback": "Solid and concrete, but tie the reliability metric to the outcome.",
    "strengths": ["Quantified latency", "Clear structure"],
    "missing_information": ["Error rate before the migration"],
    "improved_answer": (
        "I instrumented the migration with p95/p99 dashboards and tracked error rates. "
        "Latency dropped from 820 ms to 240 ms without increasing errors."
    ),
}
REPORT = {
    "summary": "You answer with concrete metrics and a clear structure.",
    "strengths": ["Concrete examples"],
    "improvements": ["Shorten introductions"],
    "next_steps": ["Rehearse two STAR stories"],
}


def _response_payload(text: str) -> dict:
    return {
        "id": "resp_integration",
        "model": "grok-test",
        "status": "completed",
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text}],
            }
        ],
        "usage": {
            "input_tokens": 10,
            "output_tokens": 5,
            "total_tokens": 15,
        },
    }


class ScriptedAPI:
    """Deterministic xAI stand-in routed by prompt intent."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.stt_bodies: list[bytes] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.endswith("/stt"):
            self.stt_bodies.append(request.content)
            return httpx.Response(
                200,
                json={
                    "text": "So, tell me about yourself.",
                    "language": "en",
                    "duration": 2.4,
                    "words": [
                        {"text": "So", "start": 0.0, "end": 0.2, "speaker": 1},
                        {"text": "tell", "start": 0.2, "end": 0.4, "speaker": 1},
                        {"text": "me", "start": 0.4, "end": 0.5, "speaker": 1},
                        {"text": "about", "start": 0.5, "end": 0.7, "speaker": 1},
                        {"text": "yourself", "start": 0.7, "end": 1.1, "speaker": 1},
                    ],
                },
            )

        body = json.loads(request.content)
        assert body.get("store") is False, "requests must never be stored server-side"
        system = " ".join(
            str(item.get("content") or "")
            for item in body.get("input", [])
            if item.get("role") == "system"
        )
        if "professional interviewer" in system:
            text = QUESTION
        elif "Evaluate the candidate" in system:
            text = json.dumps(EVALUATION)
        elif "preparation report" in system:
            text = json.dumps(REPORT)
        else:
            text = GENERATED_ANSWER
        return httpx.Response(200, json=_response_payload(text))


@pytest.fixture()
def stack(tmp_path):
    api = ScriptedAPI()
    container = ServiceContainer(
        settings_path=tmp_path / "settings.json",
        secrets_path=tmp_path / "secrets.json",
        db_path=tmp_path / "app.db",
        kb_dir=tmp_path / "chroma",
        transport=httpx.MockTransport(api),
    )
    container.app_settings.set_api_key("sk-test-integration")
    try:
        yield container, api, tmp_path
    finally:
        container.shutdown()


def _write_cv_pdf(path: Path) -> None:
    import fitz

    document = fitz.open()
    page = document.new_page()
    text = (
        "AMINE BENALI\n"
        "Senior Python Engineer\n\n"
        "EXPERIENCE\n"
        "Lead Backend Engineer at Acme SaaS\n"
        "Migrated a Django monolith to FastAPI microservices.\n"
        "Reduced p95 latency from 820 ms to 240 ms using Redis and Kafka.\n\n"
        "SKILLS\n"
        "Python, FastAPI, asyncio, PostgreSQL, Redis, Kafka, Docker, Kubernetes"
    )
    page.insert_textbox(fitz.Rect(50, 50, 550, 760), text, fontsize=11)
    document.save(str(path))
    document.close()


def _write_cv_docx(path: Path) -> None:
    import docx

    document = docx.Document()
    document.add_heading("Experience", level=1)
    document.add_paragraph("Beta Labs — Python Developer")
    document.add_paragraph(
        "Built a document ingestion platform handling 12,000 PDFs per day."
    )
    document.add_heading("Skills", level=1)
    document.add_paragraph("Python, Celery, Elasticsearch, Docker, CI/CD")
    document.save(str(path))


def _write_speech_wav(path: Path, seconds: float = 1.0) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        frames = bytearray()
        for index in range(int(16000 * seconds)):
            value = int(12000 * math.sin(2 * math.pi * 220 * index / 16000))
            frames.extend(struct.pack("<h", value))
        wav.writeframes(bytes(frames))


def test_pdf_and_docx_import_through_knowledge_service(stack):
    container, _api, tmp_path = stack
    pdf_path = tmp_path / "cv.pdf"
    docx_path = tmp_path / "experience.docx"
    _write_cv_pdf(pdf_path)
    _write_cv_docx(docx_path)

    pdf_doc = container.knowledge.ingest_file(pdf_path)
    docx_doc = container.knowledge.ingest_file(docx_path)

    assert pdf_doc.status == "indexed"
    assert pdf_doc.chunks > 0
    assert docx_doc.status == "indexed"
    assert docx_doc.chunks > 0

    documents = container.document_repo.list_all()
    assert {doc.filename for doc in documents} == {"cv.pdf", "experience.docx"}
    assert container.knowledge.stats()[0] == 2
    assert len(container.knowledge.list_entries()) >= 2

    hits = container.knowledge.search("FastAPI latency migration", limit=5)
    assert hits
    assert any("FastAPI" in hit.text or "latency" in hit.text.lower() for hit in hits)


def test_semantic_qa_matching_uses_embeddings_and_alternatives(stack):
    container, _api, _tmp_path = stack
    entry = container.knowledge.create_entry(
        category="hr_questions",
        title="Tell me about yourself.",
        content="I am a senior Python engineer focused on distributed systems.",
        alternative_questions=["Introduce yourself.", "Présentez-vous."],
        language="en",
    )

    exact = container.memory.match("Introduce yourself")
    assert exact is not None and exact.entry.id == entry.id
    assert exact.exact is True
    assert exact.confidence == pytest.approx(1.0)

    candidate = container.memory.probe("Could you tell me a little about yourself?")
    assert candidate is not None and candidate.entry.id == entry.id
    assert 0.0 < candidate.confidence <= 1.0

    assert container.memory.probe("What is your salary expectation?") is None


def test_copilot_generated_answer_is_grounded_and_persisted(stack):
    container, api, _tmp_path = stack
    session = container.copilot.create_session("en")

    message = asyncio.run(
        container.copilot.ask(session.id, "How do you design resilient APIs?")
    )

    assert message.content == GENERATED_ANSWER
    assert message.meta.get("answer_source") in {"ai", "cv", "portfolio"}
    stored = container.message_repo.list_for_session(session.id)
    assert [item.role for item in stored] == [
        MessageRole.USER.value,
        MessageRole.ASSISTANT.value,
    ]
    body = json.loads(api.requests[-1].content)
    assert body["store"] is False
    stored_session = container.session_repo.get(session.id)
    assert stored_session is not None and stored_session.title != ""


def test_saved_qa_answer_skips_the_model(stack):
    container, api, _tmp_path = stack
    container.knowledge.create_entry(
        category="hr_questions",
        title="Tell me about yourself.",
        content="I am a senior Python engineer with eight years of experience.",
        language="en",
    )
    session = container.copilot.create_session("en")
    calls_before = len(api.requests)

    message = asyncio.run(container.copilot.ask(session.id, "Tell me about yourself."))

    assert "senior Python engineer" in message.content
    assert message.meta.get("answer_source") == "saved_qa"
    assert len(api.requests) == calls_before


def test_simulation_cycle_persists_turn_and_report(stack):
    container, api, _tmp_path = stack

    async def run_cycle():
        run = container.simulation.create_run(
            mode="technical",
            language="en",
            role_title="Senior Backend Engineer",
            company="Acme SaaS",
            question_limit=4,
        )
        question = await container.simulation.next_question(run, [])
        turn = await container.simulation.submit_answer(
            run, question, "I led a Django to FastAPI migration.", "keyboard", []
        )
        report = await container.simulation.generate_report(run, [turn])
        return run, question, turn, report

    run, question, turn, report = asyncio.run(run_cycle())

    assert question == QUESTION
    assert (turn.relevance, turn.clarity, turn.technical, turn.communication) == (
        86,
        79,
        83,
        88,
    )
    assert turn.overall == 84
    assert report.overall == 84
    assert report.summary == REPORT["summary"]
    assert turn.saved_entry_id, "improved answer should be saved to the Q&A memory"

    stored_run = container.simulation_repo.get(run.id)
    assert stored_run is not None and stored_run.status == "completed"
    turns = container.simulation_repo.list_turns(run.id)
    assert len(turns) == 1 and turns[0].question == QUESTION
    assert container.simulation.report_for(stored_run).overall == 84
    assert any(
        b"professional interviewer" in request.content
        for request in api.requests
        if request.url.path.endswith("/responses")
    )


def test_recorded_audio_transcription_and_question_detection(stack):
    container, api, tmp_path = stack
    audio_path = tmp_path / "recorded_answer.wav"
    _write_speech_wav(audio_path)

    result = asyncio.run(
        container.transcription.transcribe_file(audio_path, language="en")
    )

    assert result.text == "So, tell me about yourself."
    assert result.words and result.segments
    assert result.segments[0].start == pytest.approx(0.0)
    assert api.stt_bodies, "the audio file must be uploaded to /v1/stt"
    assert b'name="file"' in api.stt_bodies[0]
    assert audio_path.read_bytes()[:4] == b"RIFF"

    question = detect_question(result.text)
    assert question is not None and "tell me about yourself" in question.lower()
    assert is_complete_question(question)


def test_sqlite_state_survives_a_restart(tmp_path):
    db_path = tmp_path / "restart.db"
    first = Database(db_path)
    first.initialize()
    sessions = SessionRepository(first)
    messages = MessageRepository(first)
    transcripts = TranscriptRepository(first)
    documents = DocumentRepository(first)
    entries = KnowledgeEntryRepository(first)
    runs = SimulationRepository(first)

    session = sessions.create("Restart safety", language="fr")
    messages.add(session.id, MessageRole.USER, "Bonjour")
    messages.add(session.id, MessageRole.ASSISTANT, "Bonjour, comment puis-je aider ?")
    transcripts.add(session.id, "Parlez-moi de vous.", speaker=1)
    document = documents.add("cv.pdf", str(tmp_path / "cv.pdf"), "pdf", 1234)
    entry = entries.create(
        category="hr_questions",
        title="Présentez-vous.",
        content="Ingénieur logiciel.",
        language="fr",
    )
    run = runs.create("hr", "fr", "Ingénieur", "Acme", 5)
    runs.add_turn(
        run.id,
        position=1,
        question="Présentez-vous.",
        answer="Je suis ingénieur logiciel.",
        answer_source="voice",
        relevance=80,
        clarity=75,
        technical=70,
        communication=85,
        feedback="Bonne structure.",
        improved_answer="Je suis ingénieur logiciel spécialisé en Python.",
        missing_information=["Années d'expérience"],
        strengths=["Clarté"],
    )
    runs.complete(run.id, {"summary": "Prêt", "overall": 77})
    first.close_all()

    second = Database(db_path)
    second.initialize()
    try:
        assert second.connection().execute("PRAGMA user_version").fetchone()[0] == 6
        restored_session = SessionRepository(second).get(session.id)
        assert restored_session is not None and restored_session.title == "Restart safety"
        assert MessageRepository(second).count_for_session(session.id) == 2
        assert len(TranscriptRepository(second).list_for_session(session.id)) == 1
        restored_docs = DocumentRepository(second).list_all()
        assert [doc.id for doc in restored_docs] == [document.id]
        restored_entries = KnowledgeEntryRepository(second).list_all()
        assert [item.id for item in restored_entries] == [entry.id]
        restored_run = SimulationRepository(second).get(run.id)
        assert restored_run is not None and restored_run.status == "completed"
        assert restored_run.report["summary"] == "Prêt"
        turns = SimulationRepository(second).list_turns(run.id)
        assert len(turns) == 1
        assert (
            turns[0].relevance,
            turns[0].clarity,
            turns[0].technical,
            turns[0].communication,
        ) == (80, 75, 70, 85)
        assert turns[0].missing_information == ["Années d'expérience"]
        assert turns[0].improved_answer.startswith("Je suis ingénieur")
    finally:
        second.close_all()
