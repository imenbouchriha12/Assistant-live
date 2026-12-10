import asyncio
from types import SimpleNamespace

import pytest

from core.exceptions import AIError, ValidationError
from database.connection import Database
from database.repositories import SimulationRepository
from services.simulation_service import (
    SimulationService,
    clean_interview_question,
    parse_evaluation,
)

EVALUATION_JSON = """\
{
  "relevance": 82,
  "clarity": 76,
  "technical_accuracy": 71,
  "communication": 88,
  "feedback": "Direct answer with a useful example. Quantify the result earlier.",
  "strengths": ["Clear ownership", "Concrete migration example"],
  "missing_information": ["Measured impact on error rate"],
  "improved_answer": "I led the Django to FastAPI migration with a zero-downtime plan."
}
"""

REPORT_JSON = """\
{
  "summary": "You gave grounded answers and explained trade-offs well.",
  "strengths": ["Ownership", "Architecture trade-offs"],
  "improvements": ["Quantify outcomes", "Tighten openings"],
  "next_steps": ["Prepare three STAR stories", "Replay the technical simulation"]
}
"""


class FakeAI:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def generate(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeKnowledge:
    def __init__(self):
        self.created = []

    def search(self, query, limit=None):
        return []

    def create_entry(self, **kwargs):
        self.created.append(kwargs)
        return SimpleNamespace(id=f"entry-{len(self.created)}")


class FakeProfile:
    def get(self):
        return {
            "full_name": "Amine Benali",
            "headline": "Senior Python Engineer",
            "location": "Paris",
            "skills": "Python, FastAPI, PostgreSQL",
            "education": "Master's in Software Engineering",
            "experience": "Led a Django to FastAPI migration at Acme.",
            "summary": "Backend engineer focused on reliable APIs.",
            "portfolio_url": "",
            "github_url": "",
            "cv_name": "amine.txt",
            "cv_path": "C:/secret/amine.txt",
        }

    def verified_block(self):
        values = self.get()
        return "\n".join(
            f"{label}: {values[field]}"
            for field, label in (
                ("full_name", "Name"),
                ("headline", "Headline"),
                ("location", "Location"),
                ("skills", "Skills"),
                ("education", "Education"),
                ("experience", "Experience"),
                ("summary", "Professional summary"),
            )
            if values[field]
        )


def _service(tmp_path, replies):
    db = Database(tmp_path / "simulation.db")
    db.initialize()
    repo = SimulationRepository(db)
    knowledge = FakeKnowledge()
    ai = FakeAI(replies)
    service = SimulationService(repo, ai, FakeProfile(), knowledge)
    return service, repo, ai, knowledge, db


def test_question_generation_is_cleaned_and_grounded(tmp_path):
    service, _repo, ai, _knowledge, db = _service(
        tmp_path, ['"Parlez-moi de la migration FastAPI."\nFollow-up idea: ignore me']
    )
    try:
        run = service.create_run("technical", "fr", "Lead Backend", "Acme", 6)
        question = asyncio.run(service.next_question(run, []))
        assert question == "Parlez-moi de la migration FastAPI."
        system = ai.calls[0][0][0]["content"]
        user = ai.calls[0][0][1]["content"]
        assert "natural conversational French" in system
        assert "technical interview" in system
        assert "Lead Backend" in system
        assert "Amine Benali" in user
        assert "C:/secret/amine.txt" not in user
    finally:
        db.close_all()


def test_duplicate_question_is_retried(tmp_path):
    service, repo, ai, _knowledge, db = _service(
        tmp_path,
        [
            "What trade-offs did you make?",
            "How did you measure the migration impact?",
        ],
    )
    try:
        run = service.create_run("pfe", "en", question_limit=5)
        first = repo.add_turn(
            run.id,
            position=1,
            question="What trade-offs did you make?",
            answer="I chose async SQLAlchemy.",
            answer_source="keyboard",
            relevance=70,
            clarity=70,
            technical=70,
            communication=70,
            feedback="Good.",
            improved_answer="I chose async SQLAlchemy.",
        )
        question = asyncio.run(service.next_question(run, [first]))
        assert question == "How did you measure the migration impact?"
        assert len(ai.calls) == 2
    finally:
        db.close_all()


def test_submit_answer_scores_persists_and_saves_qa(tmp_path):
    service, repo, _ai, knowledge, db = _service(tmp_path, [EVALUATION_JSON])
    try:
        run = service.create_run("hr", "fr", "Backend Engineer", "Acme", 4)
        turn = asyncio.run(
            service.submit_answer(
                run,
                "Parlez-moi d'une migration que vous avez menée.",
                "J'ai dirigé une migration Django vers FastAPI.",
                "microphone",
                [],
            )
        )
        assert (turn.relevance, turn.clarity, turn.technical, turn.communication) == (
            82,
            76,
            71,
            88,
        )
        assert turn.improved_answer.startswith("I led the Django")
        assert turn.saved_entry_id == "entry-1"
        assert knowledge.created[0]["category"] == "hr_questions"
        assert knowledge.created[0]["language"] == "fr"
        stored = repo.list_turns(run.id)
        assert len(stored) == 1
        refreshed = repo.get(run.id)
        assert refreshed.turn_count == 1
        assert refreshed.average_score == pytest.approx(79.25)
    finally:
        db.close_all()


def test_invalid_evaluation_is_rejected(tmp_path):
    service, _repo, _ai, _knowledge, db = _service(tmp_path, ["not json"])
    try:
        run = service.create_run("hr", "en")
        with pytest.raises(AIError):
            asyncio.run(service.evaluate_answer(run, "Tell me about yourself.", "I am..."))
    finally:
        db.close_all()


def test_report_uses_averages_and_persists(tmp_path):
    service, repo, _ai, _knowledge, db = _service(
        tmp_path, [EVALUATION_JSON, EVALUATION_JSON, REPORT_JSON]
    )
    try:
        run = service.create_run("technical", "en", question_limit=4)
        for index in range(2):
            asyncio.run(
                service.submit_answer(
                    run,
                    f"Technical question {index + 1}?",
                    "I built a reliable FastAPI service.",
                    "keyboard",
                    repo.list_turns(run.id),
                )
            )
        turns = repo.list_turns(run.id)
        report = asyncio.run(service.generate_report(run, turns))
        assert report.overall == 79
        assert report.relevance == 82
        assert report.summary.startswith("You gave grounded")
        assert len(report.next_steps) == 2
        refreshed = repo.get(run.id)
        assert refreshed.completed
        stored = service.report_for(refreshed)
        assert stored is not None and stored.improvements[0] == "Quantify outcomes"
    finally:
        db.close_all()


def test_report_falls_back_to_local_averages_when_model_fails(tmp_path):
    service, repo, _ai, _knowledge, db = _service(
        tmp_path, [EVALUATION_JSON, AIError("network down")]
    )
    try:
        run = service.create_run("internship", "en")
        asyncio.run(
            service.submit_answer(
                run,
                "Why an internship here?",
                "I want to learn from a strong engineering team.",
                "keyboard",
                [],
            )
        )
        report = asyncio.run(service.generate_report(run, repo.list_turns(run.id)))
        assert report.overall == 79
        assert "strongest area" in report.summary
        assert repo.get(run.id).completed
    finally:
        db.close_all()


def test_validation_and_cleanup(tmp_path):
    service, repo, _ai, _knowledge, db = _service(tmp_path, [])
    try:
        with pytest.raises(ValidationError):
            service.create_run("unknown", "en")
        with pytest.raises(ValidationError):
            service.create_run("hr", "ar")
        run = service.create_run("presentation", "fr")
        assert run.question_limit == 6
        service.delete_run(run.id)
        assert repo.get(run.id) is None
    finally:
        db.close_all()


def test_evaluation_parser_clamps_scores_and_requires_improved_answer():
    evaluation = parse_evaluation(
        "```json\n"
        '{"relevance": 140, "clarity": -5, "technical_accuracy": "88",'
        ' "communication": 74, "feedback": "Fine.", "strengths": ["a", "a", "b"],'
        ' "missing_information": [], "improved_answer": "A better answer."}\n'
        "```"
    )
    assert (evaluation.relevance, evaluation.clarity) == (100, 0)
    assert evaluation.technical == 88
    assert evaluation.strengths == ["a", "b"]
    with pytest.raises(AIError):
        parse_evaluation('{"relevance": 1, "improved_answer": ""}')


def test_clean_question_strips_labels_and_quotes():
    assert (
        clean_interview_question('Question 2: "How do you handle conflict?"')
        == "How do you handle conflict?"
    )
