"""Interview simulation: Grok interviewer, answer evaluation and report.

The service is GUI-independent. It supports HR, technical, project presentation,
internship and full PFE simulations in English and French, grounds every step in
the candidate's profile and knowledge base, and persists each completed turn.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from ai import prompts
from ai.grok_service import GrokService
from core.exceptions import AIError, ValidationError
from database.repositories import SimulationRepository
from models.entities import (
    RetrievedChunk,
    SimulationRun,
    SimulationTurn,
    normalize_question,
)
from services.knowledge_service import KnowledgeService
from services.profile_service import ProfileService

logger = logging.getLogger(__name__)

SIMULATION_MODES = ("hr", "technical", "presentation", "internship", "pfe")
SIMULATION_LANGUAGES = ("en", "fr")

_MODE_QUERIES = {
    "hr": "motivation strengths weaknesses teamwork conflict career goals availability",
    "technical": "technical skills software engineering architecture projects performance",
    "presentation": "professional projects academic projects project results architecture",
    "internship": "internships education academic projects motivation learning",
    "pfe": "final year project PFE architecture implementation results evaluation",
}

_QA_CATEGORY = {
    "hr": "hr_questions",
    "technical": "technical_questions",
    "presentation": "project_questions",
    "internship": "hr_questions",
    "pfe": "project_questions",
}

_CRITERIA_LABELS = {
    "en": {
        "relevance": "relevance",
        "clarity": "clarity",
        "technical": "technical accuracy",
        "communication": "communication",
    },
    "fr": {
        "relevance": "la pertinence",
        "clarity": "la clarté",
        "technical": "la précision technique",
        "communication": "la communication",
    },
}

_QUESTION_PREFIX = re.compile(
    r"^(?:question(?:\s*\d+)?\s*[:.)-]\s*|interviewer\s*:\s*|q\d+\s*[:.)-]\s*)",
    re.IGNORECASE,
)
_LEADING_MARKERS = re.compile(r"^[#*\-\s\d.)]+")
_WHITESPACE = re.compile(r"\s+")


@dataclass(slots=True)
class AnswerEvaluation:
    relevance: int
    clarity: int
    technical: int
    communication: int
    feedback: str
    strengths: list[str] = field(default_factory=list)
    missing_information: list[str] = field(default_factory=list)
    improved_answer: str = ""

    @property
    def overall(self) -> int:
        return round(
            (self.relevance + self.clarity + self.technical + self.communication) / 4
        )


@dataclass(slots=True)
class SimulationReport:
    overall: int
    relevance: int
    clarity: int
    technical: int
    communication: int
    summary: str
    strengths: list[str] = field(default_factory=list)
    improvements: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)
    questions_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall": self.overall,
            "relevance": self.relevance,
            "clarity": self.clarity,
            "technical": self.technical,
            "communication": self.communication,
            "summary": self.summary,
            "strengths": list(self.strengths),
            "improvements": list(self.improvements),
            "next_steps": list(self.next_steps),
            "questions_count": self.questions_count,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "SimulationReport | None":
        if not isinstance(data, dict) or not data:
            return None
        summary = str(data.get("summary") or "").strip()
        if not summary:
            return None
        return cls(
            overall=_score(data.get("overall")),
            relevance=_score(data.get("relevance")),
            clarity=_score(data.get("clarity")),
            technical=_score(data.get("technical")),
            communication=_score(data.get("communication")),
            summary=summary,
            strengths=_string_list(data.get("strengths")),
            improvements=_string_list(data.get("improvements")),
            next_steps=_string_list(data.get("next_steps")),
            questions_count=_score(data.get("questions_count")),
        )


def _score(value: Any) -> int:
    try:
        number = round(float(value))
    except (TypeError, ValueError):
        return 0
    return max(0, min(100, int(number)))


def _string_list(value: Any, limit: int = 8) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    cleaned: list[str] = []
    for item in value:
        text = " ".join(str(item or "").split())
        if text and text not in cleaned:
            cleaned.append(text[:500])
        if len(cleaned) >= limit:
            break
    return cleaned


def _json_object(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise AIError("The model returned an unreadable response. Please try again.")
    try:
        payload = json.loads(cleaned[start : end + 1])
    except (ValueError, TypeError) as exc:
        raise AIError("The model returned an unreadable response. Please try again.") from exc
    if not isinstance(payload, dict):
        raise AIError("The model returned an unreadable response. Please try again.")
    return payload


def parse_evaluation(text: str) -> AnswerEvaluation:
    payload = _json_object(text)
    feedback = " ".join(str(payload.get("feedback") or "").split())
    improved = str(payload.get("improved_answer") or "").strip()
    if not improved:
        raise AIError("The evaluator did not return an improved answer. Please try again.")
    return AnswerEvaluation(
        relevance=_score(payload.get("relevance")),
        clarity=_score(payload.get("clarity")),
        technical=_score(payload.get("technical_accuracy")),
        communication=_score(payload.get("communication")),
        feedback=feedback or improved[:400],
        strengths=_string_list(payload.get("strengths"), 5),
        missing_information=_string_list(payload.get("missing_information"), 6),
        improved_answer=improved[:6000],
    )


def clean_interview_question(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return ""
    question = lines[0]
    question = _QUESTION_PREFIX.sub("", question)
    question = _LEADING_MARKERS.sub("", question)
    question = question.strip().strip("\"'“”‘’*_ ")
    question = _WHITESPACE.sub(" ", question)
    if len(question) > 600:
        cut = question[:600]
        stop = cut.rfind("?")
        question = cut[: stop + 1] if stop > 120 else cut.rstrip() + "…"
    return question


class SimulationService:
    """Runs the mock-interview loop and persists its results."""

    def __init__(
        self,
        runs: SimulationRepository,
        ai: GrokService,
        profile: ProfileService,
        knowledge: KnowledgeService,
    ) -> None:
        self._runs = runs
        self._ai = ai
        self._profile = profile
        self._knowledge = knowledge

    # -- persistence -------------------------------------------------------
    def create_run(
        self,
        mode: str,
        language: str,
        role_title: str = "",
        company: str = "",
        question_limit: int = 6,
    ) -> SimulationRun:
        self._validate(mode, language)
        limit = max(4, min(12, int(question_limit)))
        return self._runs.create(
            mode=mode,
            language=language,
            role_title=role_title,
            company=company,
            question_limit=limit,
        )

    def get_run(self, run_id: str) -> SimulationRun | None:
        return self._runs.get(run_id)

    def list_runs(self, limit: int = 12) -> list[SimulationRun]:
        return self._runs.list(limit)

    def list_turns(self, run_id: str) -> list[SimulationTurn]:
        return self._runs.list_turns(run_id)

    def delete_run(self, run_id: str) -> None:
        self._runs.delete(run_id)

    @staticmethod
    def report_for(run: SimulationRun) -> SimulationReport | None:
        return SimulationReport.from_dict(run.report)

    @staticmethod
    def _validate(mode: str, language: str) -> None:
        if mode not in SIMULATION_MODES:
            raise ValidationError("Unknown interview simulation type.")
        if language not in SIMULATION_LANGUAGES:
            raise ValidationError("Interview simulations support English and French.")

    # -- prompting helpers -------------------------------------------------
    def _profile_block(self) -> str:
        verified_block = getattr(self._profile, "verified_block", None)
        if callable(verified_block):
            return verified_block()
        values = self._profile.get()
        labels = (
            ("full_name", "Name"),
            ("headline", "Headline"),
            ("location", "Location"),
            ("skills", "Skills"),
            ("education", "Education"),
            ("experience", "Experience"),
            ("summary", "Professional summary"),
            ("portfolio_url", "Portfolio"),
            ("github_url", "GitHub"),
        )
        return "\n".join(
            f"{label}: {values[field].strip()}"
            for field, label in labels
            if (values.get(field) or "").strip()
        )

    def _retrieve(self, query: str, limit: int = 8) -> list[RetrievedChunk]:
        try:
            search_verified = getattr(self._knowledge, "search_verified", None)
            if callable(search_verified):
                return search_verified(query, limit=limit)
            return self._knowledge.search(query, limit=limit)
        except Exception as exc:  # noqa: BLE001 - retrieval is best-effort
            logger.warning("Simulation retrieval failed: %s", exc)
            return []

    def _retrieval_query(self, run: SimulationRun, extra: str = "") -> str:
        parts = [
            _MODE_QUERIES.get(run.mode, ""),
            run.role_title,
            run.company,
            extra,
        ]
        return " ".join(part for part in parts if part).strip()

    # -- interview loop ----------------------------------------------------
    async def next_question(
        self, run: SimulationRun, turns: list[SimulationTurn]
    ) -> str:
        if run.status == "completed":
            raise ValidationError("This simulation is already complete.")
        if len(turns) >= run.question_limit:
            raise ValidationError("All planned questions have been answered.")

        query = self._retrieval_query(
            run,
            " ".join(turn.question for turn in turns[-2:]),
        )
        context = await asyncio.to_thread(self._retrieve, query)
        profile_block = self._profile_block()
        history = [(turn.question, turn.answer) for turn in turns]
        asked = {normalize_question(turn.question) for turn in turns}

        for attempt in range(2):
            messages = prompts.simulation_question_messages(
                mode=run.mode,
                language=run.language,
                role_title=run.role_title,
                company=run.company,
                profile_block=profile_block,
                context=context,
                turns=history,
                question_limit=run.question_limit,
            )
            text = await self._ai.generate(
                messages, temperature=0.7, max_output_tokens=350
            )
            question = clean_interview_question(text)
            if not question:
                if attempt == 0:
                    continue
                raise AIError("The interviewer could not prepare a question. Please try again.")
            if normalize_question(question) not in asked:
                return question
            logger.info("Simulation interviewer repeated a question; retrying")
        raise AIError("The interviewer repeated a question. Please retry.")

    async def evaluate_answer(
        self,
        run: SimulationRun,
        question: str,
        answer: str,
        prior_turns: list[SimulationTurn] | None = None,
    ) -> AnswerEvaluation:
        cleaned_answer = (answer or "").strip()
        if len(cleaned_answer) < 2:
            raise ValidationError("Please answer the question before requesting feedback.")
        query = self._retrieval_query(
            run, f"{question} {cleaned_answer[:500]}"
        )
        context = await asyncio.to_thread(self._retrieve, query, 6)
        messages = prompts.simulation_evaluation_messages(
            mode=run.mode,
            language=run.language,
            question=question,
            answer=cleaned_answer,
            profile_block=self._profile_block(),
            context=context,
        )
        text = await self._ai.generate(
            messages, temperature=0.25, max_output_tokens=1800
        )
        logger.info(
            "Simulation evaluated answer for run %s (%d prior turns)",
            run.id,
            len(prior_turns or []),
        )
        return parse_evaluation(text)

    async def submit_answer(
        self,
        run: SimulationRun,
        question: str,
        answer: str,
        answer_source: str,
        prior_turns: list[SimulationTurn],
        save_to_memory: bool = True,
    ) -> SimulationTurn:
        evaluation = await self.evaluate_answer(
            run, question, answer, prior_turns
        )
        return await asyncio.to_thread(
            self._record_turn,
            run,
            question,
            answer,
            answer_source,
            evaluation,
            save_to_memory,
        )

    def _record_turn(
        self,
        run: SimulationRun,
        question: str,
        answer: str,
        answer_source: str,
        evaluation: AnswerEvaluation,
        save_to_memory: bool,
    ) -> SimulationTurn:
        saved_entry_id = ""
        if save_to_memory and evaluation.improved_answer.strip():
            try:
                entry = self._knowledge.create_entry(
                    category=_QA_CATEGORY.get(run.mode, "hr_questions"),
                    title=question.strip()[:500],
                    content=evaluation.improved_answer.strip(),
                    tags=["Simulation", run.mode],
                    language=run.language,
                    difficulty="intermediate",
                    allow_duplicate=True,
                )
                saved_entry_id = entry.id
            except Exception:  # noqa: BLE001 - the turn must still be saved
                logger.exception("Could not save the improved answer to the Q&A memory")

        position = len(self._runs.list_turns(run.id)) + 1
        return self._runs.add_turn(
            run.id,
            position=position,
            question=question,
            answer=answer,
            answer_source=answer_source,
            relevance=evaluation.relevance,
            clarity=evaluation.clarity,
            technical=evaluation.technical,
            communication=evaluation.communication,
            feedback=evaluation.feedback,
            improved_answer=evaluation.improved_answer,
            missing_information=evaluation.missing_information,
            strengths=evaluation.strengths,
            saved_entry_id=saved_entry_id,
        )

    # -- report ------------------------------------------------------------
    async def generate_report(
        self, run: SimulationRun, turns: list[SimulationTurn]
    ) -> SimulationReport:
        if not turns:
            raise ValidationError("Answer at least one question before generating a report.")
        report = self._base_report(run, turns)
        try:
            # The prompt serializer truncates each field to keep the request bounded.
            messages = prompts.simulation_report_messages(
                mode=run.mode,
                language=run.language,
                role_title=run.role_title,
                company=run.company,
                averages={
                    "relevance": report.relevance,
                    "clarity": report.clarity,
                    "technical": report.technical,
                    "communication": report.communication,
                },
                turns=[
                    {
                        "question": turn.question,
                        "answer": turn.answer,
                        "relevance": str(turn.relevance),
                        "clarity": str(turn.clarity),
                        "technical": str(turn.technical),
                        "communication": str(turn.communication),
                        "feedback": turn.feedback,
                        "missing_information": turn.missing_information,
                    }
                    for turn in turns
                ],
            )
            text = await self._ai.generate(
                messages, temperature=0.35, max_output_tokens=1200
            )
            data = _json_object(text)
            report.summary = (
                " ".join(str(data.get("summary") or "").split()) or report.summary
            )
            report.strengths = _string_list(data.get("strengths"), 5) or report.strengths
            report.improvements = (
                _string_list(data.get("improvements"), 5) or report.improvements
            )
            report.next_steps = (
                _string_list(data.get("next_steps"), 5) or report.next_steps
            )
        except Exception as exc:  # noqa: BLE001 - local averages still form a report
            logger.warning("Simulation report narrative failed: %s", exc)
        await asyncio.to_thread(self._runs.complete, run.id, report.to_dict())
        return report

    def _base_report(
        self, run: SimulationRun, turns: list[SimulationTurn]
    ) -> SimulationReport:
        count = len(turns)
        relevance = round(sum(turn.relevance for turn in turns) / count)
        clarity = round(sum(turn.clarity for turn in turns) / count)
        technical = round(sum(turn.technical for turn in turns) / count)
        communication = round(sum(turn.communication for turn in turns) / count)
        overall = round((relevance + clarity + technical + communication) / 4)
        scores = {
            "relevance": relevance,
            "clarity": clarity,
            "technical": technical,
            "communication": communication,
        }
        language = run.language if run.language in ("en", "fr") else "en"
        labels = _CRITERIA_LABELS[language]
        strongest = max(scores, key=scores.get)
        weakest = min(scores, key=scores.get)
        if language == "fr":
            summary = (
                f"Vous avez répondu à {count} question(s). Votre point le plus solide "
                f"est {labels[strongest]} ({scores[strongest]} %). Axe prioritaire : "
                f"{labels[weakest]} ({scores[weakest]} %). Continuez avec des réponses "
                "structurées et des exemples vérifiés."
            )
            strengths = [
                f"{labels[strongest].capitalize()} : {scores[strongest]} % de moyenne."
            ]
            improvements = [
                f"{labels[weakest].capitalize()} : {scores[weakest]} % de moyenne."
            ]
            next_steps = [
                "Rejouez la simulation en variant les questions.",
                "Préparez un exemple STAR pour chaque expérience clé.",
            ]
        else:
            summary = (
                f"You answered {count} question(s). Your strongest area is "
                f"{labels[strongest]} ({scores[strongest]}%). The main focus area is "
                f"{labels[weakest]} ({scores[weakest]}%). Keep practising with structured, "
                "evidence-based answers."
            )
            strengths = [
                f"{labels[strongest].capitalize()}: {scores[strongest]}% average."
            ]
            improvements = [
                f"{labels[weakest].capitalize()}: {scores[weakest]}% average."
            ]
            next_steps = [
                "Replay the simulation with different questions.",
                "Prepare one STAR example for each key experience.",
            ]
        return SimulationReport(
            overall=overall,
            relevance=relevance,
            clarity=clarity,
            technical=technical,
            communication=communication,
            summary=summary,
            strengths=strengths,
            improvements=improvements,
            next_steps=next_steps,
            questions_count=count,
        )
