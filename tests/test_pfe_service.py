"""PFE subjects: CRUD, verified knowledge grounding and AI analysis."""

from __future__ import annotations

import asyncio

import pytest

from config.settings import SettingsManager
from core.exceptions import AIError, ValidationError
from database.connection import Database
from database.repositories import DocumentRepository, KnowledgeEntryRepository
from services.knowledge_service import KnowledgeService
from services.pfe_service import PFE_CATEGORY, PfeService

ANALYSIS = (
    "## Project pitch\nI built an interview assistant that grounds answers in "
    "verified knowledge.\n\n## Technical analysis\nPython and FastAPI power the API."
)


class FakeAI:
    def __init__(self, text: str = ANALYSIS) -> None:
        self.text = text
        self.calls: list[tuple[list[dict[str, str]], dict]] = []

    async def generate(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        return self.text


@pytest.fixture()
def pfe(tmp_path):
    db = Database(tmp_path / "pfe.db")
    db.initialize()
    settings = SettingsManager(tmp_path / "settings.json")
    knowledge = KnowledgeService(
        DocumentRepository(db),
        KnowledgeEntryRepository(db),
        settings,
        persist_dir=tmp_path / "chroma",
    )
    ai = FakeAI()
    yield PfeService(knowledge, ai), knowledge, ai
    db.close_all()


def save(service: PfeService, **overrides):
    payload = {
        "title": "Intelligent interview assistant",
        "tools": "Python, FastAPI, PostgreSQL",
        "company": "ACME",
        "year": "2025-2026",
        "context": "Help candidates answer live interview questions.",
        "role": "Designed the API and built the retrieval pipeline.",
        "results": "Delivered a working desktop prototype.",
    }
    payload.update(overrides)
    return service.save_project(**payload)


def test_save_creates_verified_knowledge_entry(pfe):
    service, knowledge, _ai = pfe

    project = save(service)

    assert project.title == "Intelligent interview assistant"
    assert project.tools == ["Python", "FastAPI", "PostgreSQL"]
    assert project.company == "ACME"

    entry = knowledge.get_entry(project.entry_id)
    assert entry is not None
    assert entry.category == PFE_CATEGORY
    assert entry.meta["pfe"] is True
    assert entry.meta["verified"] is True
    assert "Python, FastAPI, PostgreSQL" in entry.content

    assert service.count() == 1
    assert service.get_project(project.entry_id).title == project.title

    hits = knowledge.search_verified(
        "final year project interview assistant Python FastAPI"
    )
    assert hits
    assert any("Intelligent interview assistant" in hit.text for hit in hits)


def test_save_requires_title_and_tools(pfe):
    service, _knowledge, _ai = pfe

    with pytest.raises(ValidationError):
        save(service, title="   ")
    with pytest.raises(ValidationError):
        save(service, tools=" , ; ")


def test_analysis_is_persisted_and_language_aware(pfe):
    service, knowledge, ai = pfe
    project = save(service)

    analyzed = asyncio.run(service.analyze_project(project.entry_id, "fr"))

    assert analyzed.analysis == ANALYSIS
    assert analyzed.analysis_at
    assert ai.calls
    messages, kwargs = ai.calls[0]
    assert "PFE" in messages[0]["content"]
    assert "French" in messages[0]["content"]
    assert "Intelligent interview assistant" in messages[1]["content"]
    assert kwargs["temperature"] == 0.4

    entry = knowledge.get_entry(project.entry_id)
    assert entry.meta["analysis"] == ANALYSIS
    assert entry.meta["analysis_language"] == "fr"
    assert entry.meta["pfe"] is True
    assert service.get_project(project.entry_id).analysis == ANALYSIS

    hits = knowledge.search_verified(
        "final year project interview assistant Python FastAPI"
    )
    assert hits
    assert all("## Project pitch" not in hit.text for hit in hits)


def test_empty_analysis_is_rejected(pfe):
    service, _knowledge, ai = pfe
    ai.text = "   "
    project = save(service)

    with pytest.raises(AIError):
        asyncio.run(service.analyze_project(project.entry_id, "en"))
    assert service.get_project(project.entry_id).analysis == ""


def test_editing_reuses_the_entry_and_clears_stale_analysis(pfe):
    service, _knowledge, _ai = pfe
    project = save(service)
    asyncio.run(service.analyze_project(project.entry_id, "en"))

    updated = save(
        service,
        entry_id=project.entry_id,
        title="Smart interview assistant",
        tools="Python, FastAPI",
    )

    assert updated.entry_id == project.entry_id
    assert updated.title == "Smart interview assistant"
    assert updated.tools == ["Python", "FastAPI"]
    assert updated.analysis == ""
    assert service.count() == 1


def test_delete_removes_the_project(pfe):
    service, knowledge, _ai = pfe
    project = save(service)

    assert service.delete_project(project.entry_id) is True
    assert service.get_project(project.entry_id) is None
    assert knowledge.get_entry(project.entry_id) is None
    assert service.delete_project(project.entry_id) is False
