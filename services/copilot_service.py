"""Interview copilot workflows: sessions, answering, summaries, transcripts."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Callable

from ai.grok_service import GrokService
from core.exceptions import ValidationError
from database.repositories import (
    MessageRepository,
    SessionRepository,
    TranscriptRepository,
)
from models.entities import Message, Session, Transcript
from models.enums import MessageRole
from services.knowledge_service import KnowledgeService
from services.qa_memory_service import InterviewMemoryService
from services.question_engine import QuestionAnalysis, QuestionEngine
from transcription.transcription_service import TranscriptionService

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 6000
MAX_HISTORY_MESSAGES = 10


class CopilotService:
    def __init__(
        self,
        sessions: SessionRepository,
        messages: MessageRepository,
        transcripts: TranscriptRepository,
        ai: GrokService,
        knowledge: KnowledgeService,
        transcription: TranscriptionService,
        memory: InterviewMemoryService,
        question_engine: QuestionEngine | None = None,
    ) -> None:
        self._sessions = sessions
        self._messages = messages
        self._transcripts = transcripts
        self._ai = ai
        self._transcription = transcription
        self._engine = question_engine or QuestionEngine(knowledge, memory, ai)

    @property
    def question_engine(self) -> QuestionEngine:
        return self._engine

    # -- sessions ----------------------------------------------------------
    def create_session(self, language: str = "en") -> Session:
        return self._sessions.create(title="", language=language)

    def get_session(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    def list_sessions(self, search: str = "") -> list[Session]:
        return self._sessions.list(search=search)

    def delete_session(self, session_id: str) -> None:
        self._sessions.delete(session_id)

    def set_language(self, session_id: str, language: str) -> None:
        self._sessions.update(session_id, language=language)

    def clear_transcripts(self, session_id: str) -> None:
        self._transcripts.clear(session_id)

    def clear_all_transcripts(self) -> int:
        sessions = self._sessions.list("", limit=10000)
        for session in sessions:
            self._transcripts.clear(session.id)
        return len(sessions)

    def load_session(
        self, session_id: str
    ) -> tuple[Session, list[Message], list[Transcript]]:
        session = self._sessions.get(session_id)
        if session is None:
            raise ValidationError("This session no longer exists.")
        return (
            session,
            self._messages.list_for_session(session_id),
            self._transcripts.list_for_session(session_id),
        )

    # -- context -----------------------------------------------------------
    def _history(self, session_id: str, limit: int = MAX_HISTORY_MESSAGES) -> list[Message]:
        return self._messages.list_for_session(session_id, limit=limit, ascending=False)[::-1]

    def _transcript_tail(self, session_id: str, max_chars: int = 6000) -> str:
        transcripts = self._transcripts.list_for_session(session_id)
        text = "\n".join(t.text for t in transcripts)
        return text[-max_chars:]

    def _ensure_title(self, session: Session, question: str) -> None:
        if not session.title.strip() and question.strip():
            self._sessions.rename(session.id, question.strip()[:70])

    # -- answering ---------------------------------------------------------
    async def ask(self, session_id: str, question: str, language: str | None = None) -> Message:
        return await self._ask(session_id, question, language, on_delta=None)

    async def ask_stream(
        self,
        session_id: str,
        question: str,
        language: str | None = None,
        on_delta: Callable[[str], None] | None = None,
    ) -> Message:
        return await self._ask(session_id, question, language, on_delta=on_delta)

    async def _ask(
        self,
        session_id: str,
        question: str,
        language: str | None,
        on_delta: Callable[[str], None] | None,
    ) -> Message:
        question = (question or "").strip()
        if not question:
            raise ValidationError("Please type a question first.")
        if len(question) > MAX_QUESTION_CHARS:
            raise ValidationError("That question is too long.")
        session = self._sessions.get(session_id)
        if session is None:
            raise ValidationError("This session no longer exists.")

        history = self._history(session_id)
        user_message = self._messages.add(session.id, MessageRole.USER, question)
        self._ensure_title(session, question)

        transcript_tail = await asyncio.to_thread(self._transcript_tail, session_id)
        payload = await self._engine.answer(
            question,
            language or session.language,
            history=history,
            transcript_tail=transcript_tail,
            on_delta=on_delta,
        )
        assistant_message = self._messages.add(
            session.id,
            MessageRole.ASSISTANT,
            payload.content,
            meta=payload.meta,
        )
        self._sessions.touch(session.id)
        logger.info(
            "Answered in session %s (source=%s, topic=%s)",
            session.id,
            payload.meta.get("answer_source"),
            payload.meta.get("topic"),
        )
        del user_message
        return assistant_message

    async def auto_answer(
        self,
        session_id: str,
        language: str | None = None,
        question: str | None = None,
        analysis: QuestionAnalysis | None = None,
    ) -> Message | None:
        return await self._auto_answer(
            session_id, language, on_delta=None, question=question, analysis=analysis
        )

    async def auto_answer_stream(
        self,
        session_id: str,
        language: str | None = None,
        on_delta: Callable[[str], None] | None = None,
        question: str | None = None,
        analysis: QuestionAnalysis | None = None,
    ) -> Message | None:
        return await self._auto_answer(
            session_id,
            language,
            on_delta=on_delta,
            question=question,
            analysis=analysis,
        )

    async def _auto_answer(
        self,
        session_id: str,
        language: str | None,
        on_delta: Callable[[str], None] | None,
        question: str | None = None,
        analysis: QuestionAnalysis | None = None,
    ) -> Message | None:
        session = self._sessions.get(session_id)
        if session is None:
            raise ValidationError("This session no longer exists.")
        question = " ".join((question or "").split())
        if not question:
            transcripts = self._transcripts.list_for_session(session_id)
            if not transcripts:
                raise ValidationError("Start the microphone to capture a question first.")
            question = transcripts[-1].text.strip()
        if not question:
            raise ValidationError("The transcript is empty.")
        if len(question) > MAX_QUESTION_CHARS:
            raise ValidationError("That question is too long.")
        if analysis is None:
            analysis = self._engine.analyze(question)
        if analysis is not None:
            question = analysis.text

        transcript_tail = await asyncio.to_thread(self._transcript_tail, session_id)
        # Deliberately no chat history: earlier live answers would be copied into
        # the new one, making every question produce the same introduction.
        payload = await self._engine.answer(
            question,
            language or session.language,
            analysis=analysis,
            history=None,
            transcript_tail=transcript_tail,
            on_delta=on_delta,
        )
        meta = dict(payload.meta)
        meta["auto"] = True
        if analysis is not None:
            meta["topic"] = analysis.topic
            meta["follow_up"] = analysis.is_follow_up
        user_meta = {
            "auto": True,
            "source": "transcript",
            "topic": meta.get("topic", "general"),
            "follow_up": bool(meta.get("follow_up")),
        }
        self._messages.add(session.id, MessageRole.USER, question, meta=user_meta)
        self._ensure_title(session, question)
        message = self._messages.add(
            session.id,
            MessageRole.ASSISTANT,
            payload.content,
            meta=meta,
        )
        self._sessions.touch(session.id)
        return message

    async def summarize(
        self, session_id: str, language: str | None = None, label: str = ""
    ) -> Message:
        session = self._sessions.get(session_id)
        if session is None:
            raise ValidationError("This session no longer exists.")
        transcript = await asyncio.to_thread(self._transcript_tail, session_id, 12000)
        if not transcript:
            raise ValidationError("There is no interview transcript to summarize yet.")
        if label:
            self._messages.add(session.id, MessageRole.USER, label, meta={"task": "summary"})
        answer = await self._ai.summarize(transcript, language or session.language)
        message = self._messages.add(
            session.id, MessageRole.ASSISTANT, answer, meta={"task": "summary"}
        )
        self._sessions.touch(session.id)
        return message

    async def followups(
        self, session_id: str, language: str | None = None, label: str = ""
    ) -> Message:
        session = self._sessions.get(session_id)
        if session is None:
            raise ValidationError("This session no longer exists.")
        transcript = await asyncio.to_thread(self._transcript_tail, session_id, 12000)
        if not transcript:
            transcript = f"Role: {session.role_title or 'candidate'}. Company: {session.company or 'unknown'}."
        if label:
            self._messages.add(session.id, MessageRole.USER, label, meta={"task": "followups"})
        answer = await self._ai.followups(transcript, language or session.language)
        message = self._messages.add(
            session.id, MessageRole.ASSISTANT, answer, meta={"task": "followups"}
        )
        self._sessions.touch(session.id)
        return message

    # -- transcription -----------------------------------------------------
    def start_live(self, loop, on_update, on_error=None, on_close=None, **kwargs):
        """Delegate to the GUI-independent streaming service."""
        return self._transcription.start_live(
            loop,
            on_update,
            on_error=on_error,
            on_close=on_close,
            **kwargs,
        )

    def add_transcript(
        self,
        session_id: str,
        text: str,
        speaker: int | None = None,
        source: str = "microphone",
    ) -> Transcript:
        """Persist one finalized utterance produced by the live stream."""
        session = self._sessions.get(session_id)
        if session is None:
            raise ValidationError("This session no longer exists.")
        content = " ".join((text or "").split())
        if not content:
            raise ValidationError("The transcript is empty.")
        transcript = self._transcripts.add(
            session.id, content, source=source, speaker=speaker
        )
        self._sessions.touch(session.id)
        return transcript

    async def transcribe_file(
        self,
        session_id: str,
        audio_path: Path,
        language: str | None = None,
        source: str = "file",
    ) -> list[Transcript]:
        """Transcribe a recording/import through the REST endpoint and store it."""
        session = self._sessions.get(session_id)
        if session is None:
            raise ValidationError("This session no longer exists.")
        result = await self._transcription.transcribe_file(Path(audio_path), language)

        added: list[Transcript] = []
        seen: set[str] = set()
        for segment in result.segments:
            key = " ".join(segment.text.casefold().split())
            if not key or key in seen:
                continue
            seen.add(key)
            added.append(
                self._transcripts.add(
                    session.id,
                    segment.text,
                    source=source,
                    speaker=segment.speaker,
                )
            )
        if not added and result.text.strip():
            added.append(self._transcripts.add(session.id, result.text, source=source))
        if added:
            self._sessions.touch(session.id)
        return added

    # -- direct chat -------------------------------------------------------
    async def chat(
        self, session_id: str, message: str, language: str | None = None
    ) -> Message:
        return await self.ask(session_id, message, language)
