import json

import pytest

from config.constants import QA_MATCH_MAX_THRESHOLD
from config.settings import SettingsManager
from core.exceptions import DuplicateQuestionError
from database.connection import Database
from database.repositories import DocumentRepository, KnowledgeEntryRepository
from services.knowledge_service import KnowledgeService
from services.qa_memory_service import (
    InterviewMemoryService,
    detect_language,
    normalize_text,
)


def _make_memory(tmp_path, name="kb"):
    database = Database(tmp_path / f"{name}.db")
    database.initialize()
    settings = SettingsManager(tmp_path / f"{name}.json")
    knowledge = KnowledgeService(
        DocumentRepository(database),
        KnowledgeEntryRepository(database),
        settings,
        persist_dir=tmp_path / f"{name}_chroma",
    )
    return InterviewMemoryService(knowledge, settings), knowledge, settings, database


@pytest.fixture()
def qa_memory(tmp_path):
    memory, knowledge, settings, database = _make_memory(tmp_path)
    yield memory, knowledge, settings
    database.close_all()


def _intro_entry(knowledge):
    return knowledge.create_entry(
        category="hr_questions",
        title="Présentez-vous.",
        content="Je suis ingénieur logiciel avec huit ans d'expérience.",
        tags=["introduction", "parcours"],
        alternative_questions=[
            "Parlez-moi de votre parcours.",
            "Can you introduce yourself?",
            "Tell me about yourself.",
        ],
        language="fr",
        difficulty="advanced",
    )


def test_normalization_and_language_detection():
    assert normalize_text("  Présentez-vous !  ") == "presentez vous"
    assert normalize_text("مَا هِيَ نِقَاطُ قُوَّتِكَ؟") == "ما هي نقاط قوتك"
    assert detect_language("Parlez-moi de votre parcours.") == "fr"
    assert detect_language("مَا هِيَ نِقَاطُ قُوَّتِكَ؟") == "ar"
    assert detect_language("Tell me about yourself.") == "en"


def test_exact_match_across_alternative_phrasings(qa_memory):
    memory, knowledge, _settings = qa_memory
    entry = _intro_entry(knowledge)

    candidate = memory.probe("Can you introduce yourself?")

    assert candidate is not None
    assert candidate.exact is True
    assert candidate.confidence == 1.0
    assert candidate.entry.id == entry.id
    assert candidate.matched_question == "Can you introduce yourself?"
    assert candidate.language == "en"
    assert memory.match("Can you introduce yourself?") is not None

    normalized = memory.probe("presentez vous")
    assert normalized is not None
    assert normalized.exact is True
    assert normalized.entry.id == entry.id


def test_unverified_questions_are_not_recalled(qa_memory):
    memory, knowledge, _settings = qa_memory
    entry = _intro_entry(knowledge)

    assert knowledge.set_entry_verified(entry.id, False) is True
    assert memory.probe("Can you introduce yourself?") is None

    assert knowledge.set_entry_verified(entry.id, True) is True
    assert memory.probe("Can you introduce yourself?") is not None


def test_paraphrase_is_candidate_but_threshold_is_configurable(qa_memory):
    memory, knowledge, settings = qa_memory
    _intro_entry(knowledge)

    candidate = memory.probe("Tell me a little about yourself.")
    assert candidate is not None
    assert 0.4 < candidate.confidence < 1.0
    assert memory.match("Tell me a little about yourself.") is None

    settings.set("qa.match_threshold", 0.99)
    assert memory.match("Tell me a little about yourself.") is None

    settings.set("qa.match_threshold", 0.60)
    assert memory.threshold == 0.60
    assert memory.match("Tell me a little about yourself.") is not None

    settings.set("qa.match_threshold", 2.0)
    assert memory.threshold == QA_MATCH_MAX_THRESHOLD


def test_unrelated_questions_never_return_a_saved_answer(qa_memory):
    memory, knowledge, _settings = qa_memory
    _intro_entry(knowledge)

    for question in (
        "What is your salary expectation?",
        "How do you design APIs?",
        "Quel est votre salaire actuel ?",
    ):
        assert memory.probe(question) is None
        assert memory.match(question) is None


def test_alternative_questions_participate_in_duplicate_detection(qa_memory):
    _memory, knowledge, _settings = qa_memory
    _intro_entry(knowledge)

    with pytest.raises(DuplicateQuestionError):
        knowledge.create_entry(
            category="hr_questions",
            title="Parlez-moi de votre parcours.",
            content="Une autre réponse.",
        )


def test_management_search_and_filters(qa_memory):
    memory, knowledge, _settings = qa_memory
    entry = _intro_entry(knowledge)

    hits = memory.search("parcours")
    assert hits
    assert hits[0].entry.id == entry.id

    assert memory.search("", language="fr", difficulty="advanced")
    assert memory.search("", language="ar") == []
    assert memory.search("", difficulty="beginner") == []
    assert memory.search("", category="hr_questions")


def test_json_export_import_roundtrip_and_duplicate_skip(qa_memory, tmp_path):
    memory, knowledge, _settings = qa_memory
    _intro_entry(knowledge)
    path = tmp_path / "qa.json"

    assert memory.export_file(path) == 1
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload[0]["question"] == "Présentez-vous."
    assert payload[0]["alternative_questions"] == [
        "Parlez-moi de votre parcours.",
        "Can you introduce yourself?",
        "Tell me about yourself.",
    ]
    assert payload[0]["keywords"] == ["introduction", "parcours"]
    assert payload[0]["language"] == "fr"
    assert payload[0]["difficulty"] == "advanced"

    imported_memory, imported_knowledge, _settings2, database = _make_memory(
        tmp_path, "import"
    )
    try:
        result = imported_memory.import_file(path)
        assert (result.created, result.skipped) == (1, 0)
        imported = imported_knowledge.list_questions()[0]
        assert imported.title == "Présentez-vous."
        assert imported.language == "fr"
        assert imported.difficulty == "advanced"
        assert imported.tags == ["introduction", "parcours"]
        assert imported.alternative_questions == payload[0]["alternative_questions"]

        again = imported_memory.import_file(path)
        assert (again.created, again.skipped) == (0, 1)
        assert len(imported_knowledge.list_questions()) == 1
    finally:
        database.close_all()


def test_csv_export_import_roundtrip(qa_memory, tmp_path):
    memory, knowledge, _settings = qa_memory
    _intro_entry(knowledge)
    path = tmp_path / "qa.csv"

    assert memory.export_file(path) == 1
    header = path.read_text(encoding="utf-8-sig").splitlines()[0]
    assert header == (
        "question,answer,alternative_questions,category,keywords,language,difficulty"
    )

    imported_memory, imported_knowledge, _settings2, database = _make_memory(
        tmp_path, "csv_import"
    )
    try:
        result = imported_memory.import_file(path)
        assert (result.created, result.skipped) == (1, 0)
        imported = imported_knowledge.list_questions()[0]
        assert imported.alternative_questions == [
            "Parlez-moi de votre parcours.",
            "Can you introduce yourself?",
            "Tell me about yourself.",
        ]
        assert imported.tags == ["introduction", "parcours"]
    finally:
        database.close_all()
