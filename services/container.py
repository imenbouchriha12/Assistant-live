"""Composition root: builds and owns all application services."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from ai.grok_client import GrokClient
from ai.grok_service import GrokService
from config import paths
from config.settings import SettingsManager
from core.async_runner import AsyncRunner
from core.i18n import Translator
from core.security import SecretStore
from database.connection import Database
from database.repositories import (
    DocumentRepository,
    KnowledgeEntryRepository,
    MessageRepository,
    SessionRepository,
    SimulationRepository,
    TranscriptRepository,
)
from knowledge_base.vector_store import VectorStore
from services.copilot_service import CopilotService
from services.knowledge_service import KnowledgeService
from services.pfe_service import PfeService
from services.profile_service import ProfileService
from services.qa_memory_service import InterviewMemoryService
from services.question_engine import QuestionEngine
from services.settings_service import AppSettings
from services.simulation_service import SimulationService
from services.update_service import UpdateService
from transcription.transcription_service import TranscriptionService

if TYPE_CHECKING:
    import httpx

logger = logging.getLogger(__name__)


class ServiceContainer:
    """Lazily-scoped singleton graph for the desktop app."""

    def __init__(
        self,
        settings_path: Path | None = None,
        secrets_path: Path | None = None,
        db_path: Path | None = None,
        kb_dir: Path | None = None,
        transport: "httpx.AsyncBaseTransport | None" = None,
    ) -> None:
        self.settings = SettingsManager(settings_path)
        self.secrets = SecretStore(secrets_path)
        self.i18n = Translator(language=self.settings.get_str("ui.language", "en"))
        self.app_settings = AppSettings(self.settings, self.secrets)

        self.db = Database(db_path or paths.database_file())
        self.db.initialize()

        self.session_repo = SessionRepository(self.db)
        self.message_repo = MessageRepository(self.db)
        self.transcript_repo = TranscriptRepository(self.db)
        self.document_repo = DocumentRepository(self.db)
        self.entry_repo = KnowledgeEntryRepository(self.db)
        self.simulation_repo = SimulationRepository(self.db)

        self.runner = AsyncRunner()
        self.updates = UpdateService(transport=transport)
        self.grok = GrokClient(
            base_url_provider=lambda: self.app_settings.base_url,
            api_key_provider=lambda: self.app_settings.api_key,
            provider_provider=lambda: self.app_settings.provider,
            timeout=self.app_settings.timeout,
            max_retries=self.app_settings.max_retries,
            transport=transport,
        )
        self.ai = GrokService(self.grok, self.settings)
        self.knowledge = KnowledgeService(
            self.document_repo, self.entry_repo, self.settings, persist_dir=kb_dir
        )
        self.profile = ProfileService(self.app_settings, self.knowledge)
        self.pfe = PfeService(self.knowledge, self.ai)
        self.memory = InterviewMemoryService(self.knowledge, self.settings)
        self.transcription = TranscriptionService(self.grok, self.settings)
        self.question_engine = QuestionEngine(
            self.knowledge, self.memory, self.ai, profile=self.profile
        )
        self.simulation = SimulationService(
            self.simulation_repo, self.ai, self.profile, self.knowledge
        )
        self.copilot = CopilotService(
            sessions=self.session_repo,
            messages=self.message_repo,
            transcripts=self.transcript_repo,
            ai=self.ai,
            knowledge=self.knowledge,
            transcription=self.transcription,
            memory=self.memory,
            question_engine=self.question_engine,
        )
        logger.info("Service container ready (data dir: %s)", paths.data_dir())

    def warm_vector_store(self) -> VectorStore:
        """Pre-load ChromaDB (slow import) from a worker thread."""
        return self.knowledge._vector_store()  # noqa: SLF001 - intentional warm-up

    def shutdown(self) -> None:
        logger.info("Shutting down services")
        try:
            future = asyncio.run_coroutine_threadsafe(self.grok.aclose(), self.runner.loop)
            future.result(timeout=2.0)
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass
        self.runner.shutdown()
        self.db.close_all()
