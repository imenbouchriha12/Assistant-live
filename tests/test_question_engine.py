import asyncio

import pytest

from models.entities import KnowledgeEntry, RetrievedChunk
from services.question_engine import (
    QuestionAnalysis,
    QuestionEngine,
    classify_topic,
    clean_question_text,
)
from services.qa_memory_service import QAMatch


class FakeAI:
    def __init__(self) -> None:
        self.calls = 0
        self.last_kwargs = None

    async def answer_question(self, **kwargs):
        self.calls += 1
        self.last_kwargs = kwargs
        on_delta = kwargs.get("on_delta")
        if on_delta is not None:
            on_delta("AI answer.")
        return "AI answer."


class FakeKnowledge:
    def __init__(self, chunks=None, fail=False, exact=None, targeted=None) -> None:
        self.chunks = chunks or []
        self.fail = fail
        self.exact = exact
        self.targeted = targeted or []
        self.targeted_calls = []

    def search(self, query, limit=None):
        if self.fail:
            raise RuntimeError("vector store offline")
        return list(self.chunks)

    def search_in_categories(self, query, categories, limit=None):
        self.targeted_calls.append((query, tuple(categories), limit))
        return list(self.targeted)

    def find_saved_answer(self, query):
        return self.exact


class FakeMemory:
    def __init__(self, candidate=None, threshold=0.78) -> None:
        self.candidate = candidate
        self.threshold = threshold

    def probe(self, question):
        return self.candidate

    def is_confident(self, candidate):
        return candidate is not None and candidate.confidence >= self.threshold


def make_engine(chunks=None, candidate=None, fail=False, targeted=None):
    ai = FakeAI()
    engine = QuestionEngine(
        FakeKnowledge(chunks=chunks, fail=fail, targeted=targeted),
        FakeMemory(candidate=candidate),
        ai,
    )
    return engine, ai


def chunk(filename="cv.txt", score=0.9, category="cv", kind="fact", **extra):
    return RetrievedChunk(
        document_id=extra.pop("document_id", "doc-1"),
        filename=filename,
        text=extra.pop("text", "Eight years with Python, FastAPI and SQL."),
        score=score,
        category=category,
        kind=kind,
        **extra,
    )


def entry(eid="qa-1", title="Tell me about yourself.", content="Saved answer."):
    return KnowledgeEntry(
        id=eid,
        category="hr_questions",
        title=title,
        content=content,
        kind="qa",
        source_type="manual",
        source_name=title,
    )


def test_clean_question_text_strips_fillers_and_framing():
    assert clean_question_text("Um, so, tell me about yourself?") == (
        "Tell me about yourself?"
    )
    assert clean_question_text(
        "So, pouvez-vous me dire, quelle est votre expérience avec Python?"
    ) == "Quelle est votre expérience avec Python?"
    assert clean_question_text("Juste une question : est-ce que vous utilisez Git ?") == (
        "Est-ce que vous utilisez Git?"
    )


@pytest.mark.parametrize(
    ("question", "topic"),
    [
        ("Parlez-moi de vous.", "introduction"),
        ("Why do you want to work at this company?", "motivation"),
        ("Tell me about your internship at Acme.", "internship"),
        ("Have you worked with machine learning before?", "ai_ml"),
        ("How would you design a system for a chat app?", "architecture"),
        (
            "Qu'est-ce que la programmation orientée objet ?",
            "programming",
        ),
        ("Tell me about a time you had a conflict with a teammate.", "behavioral"),
        ("Tell me about your last project.", "projects"),
        ("Can you walk me through your PFE?", "projects"),
        ("Parlez-moi de votre projet de fin d'études.", "projects"),
        ("Quel était le sujet de votre mémoire ?", "projects"),
        ("حدثني عن مشروع التخرج الخاص بك.", "projects"),
        ("When can you start?", "availability"),
        ("What is a database index?", "technical"),
        ("What are your strengths and weaknesses?", "hr"),
        ("Do you like this weather?", "general"),
    ],
)
def test_classify_topic(question, topic):
    assert classify_topic(question) == topic


def test_classify_background_and_possessive_project_variants():
    assert classify_topic("Parlez-moi de votre parcours.") == "background"
    assert classify_topic("Parlez-moi de ton parcours.") == "background"
    assert classify_topic("Parlez-moi de tes projets.") == "projects"
    assert classify_topic("Parlez-moi de vos projets.") == "projects"
    assert classify_topic("Présentez-vous.") == "introduction"


def test_short_presentez_vous_is_detected_and_answerable():
    engine, _ai = make_engine()

    analysis = engine.analyze("Présentez-vous.", now=1.0)

    assert analysis is not None
    assert analysis.topic == "introduction"
    assert engine.should_answer(analysis, now=1.0)


def test_project_question_puts_portfolio_chunks_first():
    github = chunk(
        filename="github.com/imenb/chatbot",
        category="professional_projects",
        text="GitHub repository: chatbot — FastAPI backend with RAG.",
        score=0.45,
        source_type="github_repo",
    )
    engine, ai = make_engine(
        chunks=[chunk(filename="cv.pdf", text="General CV summary.", score=0.9)],
        targeted=[github],
    )

    asyncio.run(engine.answer("Parlez-moi de tes projets.", "fr"))

    context = ai.last_kwargs["context"]
    assert context[0].source_type == "github_repo"
    assert ai.last_kwargs["question_kind"] == "projects"


def test_targeted_retrieval_picks_one_chunk_per_project():
    engine, ai = make_engine(
        targeted=[
            chunk(document_id="repo-a", text="A1", category="professional_projects"),
            chunk(document_id="repo-a", text="A2", category="professional_projects"),
            chunk(document_id="repo-b", text="B1", category="professional_projects"),
            chunk(document_id="repo-c", text="C1", category="professional_projects"),
        ]
    )

    asyncio.run(engine.answer("Parlez-moi de tes projets.", "fr"))

    documents = [item.document_id for item in ai.last_kwargs["context"]]
    assert documents == ["repo-a", "repo-b", "repo-c"]


def test_background_question_puts_education_chunks_first():
    education = chunk(
        filename="cv.pdf",
        category="education",
        text="ESPRIT engineering degree, 2018-2023.",
        score=0.5,
    )
    engine, ai = make_engine(
        chunks=[chunk(filename="cv.pdf", text="General CV summary.", score=0.9)],
        targeted=[education],
    )

    asyncio.run(engine.answer("Parlez-moi de votre parcours.", "fr"))

    context = ai.last_kwargs["context"]
    assert context[0].category == "education"
    assert ai.last_kwargs["question_kind"] == "background"


def test_analyze_extracts_last_complete_question():
    engine, _ai = make_engine()
    text = (
        "Thanks for joining us today. Um, so tell me about yourself? "
        "We will start with that."
    )
    analysis = engine.analyze(text, now=10.0)

    assert analysis is not None
    assert analysis.text == "Tell me about yourself?"
    assert analysis.topic == "introduction"
    assert analysis.confidence >= 0.9


def test_analyze_recovers_question_buried_in_a_punctuation_free_run_on():
    engine, _ai = make_engine()
    text = "merci beaucoup thank you thank you comment tu réaliser et de spark"

    assert engine.analyze(text) is None

    analysis = engine.analyze(text, allow_tail=True)
    assert analysis is not None
    assert analysis.text == "Comment tu realiser et de spark"
    assert analysis.topic == "general"


def test_analyze_keeps_statement_after_know_off_the_question_tail():
    engine, _ai = make_engine()
    assert engine.analyze("I know what you did there", allow_tail=True) is None


def test_analyze_partial_requires_question_mark():
    engine, _ai = make_engine()
    assert engine.analyze_partial("Can you tell me about your expe", now=1.0) is None
    analysis = engine.analyze_partial(
        "Can you tell me about your experience with FastAPI?", now=2.0
    )
    assert analysis is not None
    assert analysis.text == "Can you tell me about your experience with FastAPI?"


def test_follow_up_inherits_previous_topic_and_context():
    engine, _ai = make_engine()
    first = engine.analyze("Tell me about your last project.", now=100.0)
    assert first is not None and first.topic == "projects"
    assert engine.should_answer(first, now=100.0)

    follow_up = engine.analyze("Why?", now=101.0)

    assert follow_up is not None
    assert follow_up.is_follow_up is True
    assert follow_up.topic == "projects"
    assert follow_up.context_question == first.text
    assert "Tell me about your last project." in follow_up.retrieval_text
    assert engine.should_answer(follow_up, now=101.0)


def test_should_answer_rejects_short_and_repeated_questions():
    engine, _ai = make_engine()
    short = QuestionAnalysis(text="Why?", normalized="why", topic="general")
    assert engine.should_answer(short, now=1.0) is False

    analysis = engine.analyze("Tell me about your last project.", now=10.0)
    assert engine.should_answer(analysis, now=10.0) is True
    assert engine.should_answer(analysis, now=11.0) is False

    repeated = engine.analyze("Tell me about your last project?", now=12.0)
    assert engine.should_answer(repeated, now=12.0) is False


def test_should_answer_accepts_each_sequential_live_question():
    engine, _ai = make_engine()

    first = engine.analyze("Tell me about yourself.", now=100.0)
    assert engine.should_answer(first, now=100.0)

    second = engine.analyze("What are your strengths?", now=106.0)
    assert engine.should_answer(second, now=106.0)

    third = engine.analyze("Why do you want this role?", now=112.0)
    assert engine.should_answer(third, now=112.0)


def test_should_answer_treats_extensions_as_the_same_question_only_briefly():
    engine, _ai = make_engine()
    base = engine.analyze("How do you handle conflict?", now=100.0)
    assert engine.should_answer(base, now=100.0)

    # A streaming partial refined into its final must not be answered twice.
    refined = engine.analyze("How do you handle conflict with a manager?", now=103.0)
    assert engine.should_answer(refined, now=103.0) is False

    # A genuinely new question sharing the opener is answered later on.
    later = engine.analyze("How do you handle conflict with a manager?", now=125.0)
    assert engine.should_answer(later, now=125.0) is True


def test_confident_saved_answer_skips_ai():
    saved = entry()
    candidate = QAMatch(
        entry=saved,
        confidence=0.94,
        matched_question=saved.title,
        language="en",
        exact=True,
    )
    engine, ai = make_engine(candidate=candidate)
    deltas = []

    payload = asyncio.run(
        engine.answer(
            "Tell me about yourself.",
            "en",
            on_delta=deltas.append,
        )
    )

    assert ai.calls == 0
    assert payload.content == saved.content
    assert payload.meta["answer_source"] == "saved_qa"
    assert payload.meta["confidence"] == 0.94
    assert payload.meta["match_exact"] is True
    assert "".join(deltas) == saved.content


def test_generated_answers_are_cached_per_question_and_language():
    engine, ai = make_engine(chunks=[chunk()])

    first = asyncio.run(engine.answer("How do you test async code?", "en"))
    second = asyncio.run(engine.answer("How do you test async code?", "en"))

    assert ai.calls == 1
    assert first.cached is False
    assert second.cached is True
    assert second.meta["cached"] is True
    assert second.content == first.content

    asyncio.run(engine.answer("How do you test async code?", "fr"))
    assert ai.calls == 2


def test_document_sources_map_to_cv_portfolio_and_ai():
    engine, ai = make_engine(chunks=[chunk(filename="cv.txt", score=0.88)])
    cv_answer = asyncio.run(engine.answer("What is your experience?", "en"))
    assert cv_answer.meta["answer_source"] == "cv"
    assert cv_answer.meta["confidence"] == 0.88
    assert cv_answer.meta["needs_confirmation"] is False
    assert ai.last_kwargs["question_kind"] == "general"

    engine, _ai = make_engine(
        chunks=[chunk(filename="portfolio.md", category="professional_projects", score=0.7)]
    )
    portfolio_answer = asyncio.run(engine.answer("Describe your project.", "en"))
    assert portfolio_answer.meta["answer_source"] == "portfolio"

    engine, _ai = make_engine()
    ai_answer = asyncio.run(engine.answer("What is a database index?", "en"))
    assert ai_answer.meta["answer_source"] == "ai"
    assert ai_answer.meta["confidence"] == 0.0
    assert ai_answer.meta["needs_confirmation"] is True


def test_retrieval_failure_still_answers():
    engine, ai = make_engine(fail=True)

    payload = asyncio.run(engine.answer("What is a database index?", "en"))

    assert payload.content == "AI answer."
    assert ai.calls == 1
    assert payload.meta["answer_source"] == "ai"
    assert payload.meta["needs_confirmation"] is True


def test_reset_session_forgets_follow_up_context_only():
    engine, ai = make_engine(chunks=[chunk()])
    first = engine.analyze("Tell me about your last project.", now=1.0)
    assert engine.should_answer(first, now=1.0)

    engine.reset_session()

    follow_up = engine.analyze("Why?", now=2.0)
    assert follow_up is None or follow_up.is_follow_up is False
    assert asyncio.run(engine.answer("How do you test async code?", "en")).content
    assert ai.calls == 1


def test_verified_profile_is_forwarded_to_the_model():
    class FakeProfile:
        def verified_block(self):
            return "Name: Amine Benali\nEducation: ESPRIT engineering degree"

    ai = FakeAI()
    engine = QuestionEngine(
        FakeKnowledge(), FakeMemory(), ai, profile=FakeProfile()
    )

    asyncio.run(engine.answer("Tell me about your degree.", "en"))

    assert ai.last_kwargs["profile_block"] == (
        "Name: Amine Benali\nEducation: ESPRIT engineering degree"
    )
