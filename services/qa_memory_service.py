"""Intelligent recall of prepared interview questions and answers.

Matching is fully local: questions are normalised, the incoming language is
detected, and every saved question (including its alternative phrasings) is
scored with lexical overlap plus deterministic embeddings. A configurable
threshold decides whether the prepared answer is trustworthy enough to return
without calling the model.
"""

from __future__ import annotations

import csv
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from config.constants import (
    DEFAULT_QA_MATCH_THRESHOLD,
    QA_DIFFICULTIES,
    QA_MATCH_MAX_THRESHOLD,
    QA_MATCH_MIN_THRESHOLD,
    SUPPORTED_LANGUAGES,
)
from config.settings import SettingsManager
from core.exceptions import DuplicateQuestionError, ValidationError
from database.repositories import clean_questions
from knowledge_base.embeddings import HashingEmbedder
from models.entities import KnowledgeEntry, KnowledgeHit
from services.knowledge_service import KnowledgeService

logger = logging.getLogger(__name__)

MIN_CANDIDATE_SCORE = 0.22
_AMBIGUITY_MARGIN = 0.03
_AMBIGUITY_PENALTY = 0.05
_MATCH_WEIGHT_SEMANTIC = 0.75
_MATCH_WEIGHT_LEXICAL = 0.25

_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_WS_RE = re.compile(r"\s+", re.UNICODE)
_ARABIC_MARKS_RE = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")
_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
_ACCENTED_RE = re.compile(r"[àâäçéèêëîïôöùûüÿœæ]", re.IGNORECASE)

_FRENCH_HINTS = frozenset(
    "le la les des du une est vous votre vos nous avec pour dans sur que qui "
    "comment pourquoi parlez parle presente presentez parcours experience "
    "entreprise qualites defauts motivation poste equipe".split()
)

_STOPWORDS = frozenset(
    "a an the and or but to of in on at for from with about as is are was were "
    "be been being do does did have has had can could would should will shall may "
    "might must not no yes so such very just also please me my you your we our i "
    "he she it they them their us this that these those what how why when where "
    "which who le la les un une des du de et ou mais a au aux en dans sur pour par "
    "avec sans que qui quoi dont ou est etes suis es sommes sont ai as avons avez "
    "ont ce cette ces cet mon ma mes ton ta tes son sa ses notre nos votre vos leur "
    "leurs je tu il elle on nous vous ils elles moi toi se ne pas plus tres aussi "
    "comment pourquoi quel quelle quels quelles في من على إلى عن مع أن إن كان كانت "
    "هو هي هم هذا هذه ذلك التي الذي و أو لا ما هل كيف لماذا أين متى".split()
)


def normalize_text(text: str) -> str:
    """Case-fold, strip accents and Arabic diacritics, then collapse spacing."""
    lowered = unicodedata.normalize("NFKD", (text or "").casefold())
    stripped = "".join(char for char in lowered if not unicodedata.combining(char))
    stripped = _ARABIC_MARKS_RE.sub("", stripped)
    stripped = _PUNCT_RE.sub(" ", stripped)
    return _WS_RE.sub(" ", stripped).strip()


def detect_language(text: str) -> str:
    """Heuristic language detection for the three supported languages."""
    raw = (text or "").strip()
    if not raw:
        return "en"
    if _ARABIC_RE.search(raw):
        return "ar"
    if _ACCENTED_RE.search(raw):
        return "fr"
    tokens = set(normalize_text(raw).split())
    if tokens & _FRENCH_HINTS:
        return "fr"
    return "en"


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in normalize_text(text).split()
        if len(token) > 1 and token not in _STOPWORDS
    }


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


@dataclass(slots=True)
class QAMatch:
    entry: KnowledgeEntry
    confidence: float
    matched_question: str
    language: str
    exact: bool = False


@dataclass(slots=True)
class ImportResult:
    created: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.created + self.skipped


class InterviewMemoryService:
    """Matches incoming questions against prepared answers."""

    def __init__(
        self,
        knowledge: KnowledgeService,
        settings: SettingsManager,
    ) -> None:
        self._knowledge = knowledge
        self._settings = settings
        self._embedder = HashingEmbedder()
        self._cache: dict[str, tuple[list[float], set[str]]] = {}

    # -- configuration -----------------------------------------------------
    @property
    def threshold(self) -> float:
        value = self._settings.get_float(
            "qa.match_threshold", DEFAULT_QA_MATCH_THRESHOLD
        )
        return max(QA_MATCH_MIN_THRESHOLD, min(QA_MATCH_MAX_THRESHOLD, value))

    # -- matching ----------------------------------------------------------
    def _variant_data(self, text: str) -> tuple[list[float], set[str]]:
        key = normalize_text(text)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        data = (self._embedder.embed_one(key), _tokens(key))
        if len(self._cache) > 20_000:
            self._cache.clear()
        self._cache[key] = data
        return data

    def _score_variant(
        self,
        query_norm: str,
        query_vector: list[float],
        query_tokens: set[str],
        variant: str,
    ) -> tuple[float, bool]:
        variant_norm = normalize_text(variant)
        if not variant_norm:
            return 0.0, False
        if variant_norm == query_norm:
            return 1.0, True
        vector, tokens = self._variant_data(variant_norm)
        semantic = max(0.0, _cosine(query_vector, vector))
        lexical = _jaccard(query_tokens, tokens)
        score = (
            _MATCH_WEIGHT_SEMANTIC * semantic + _MATCH_WEIGHT_LEXICAL * lexical
        )
        return score, False

    def _score_entry(
        self,
        entry: KnowledgeEntry,
        query_norm: str,
        query_vector: list[float],
        query_tokens: set[str],
    ) -> tuple[float, str, bool]:
        best_score = 0.0
        best_question = ""
        best_exact = False
        variants = [entry.title, *entry.alternative_questions]
        for variant in variants:
            score, exact = self._score_variant(
                query_norm, query_vector, query_tokens, variant
            )
            if score > best_score:
                best_score, best_question, best_exact = score, variant, exact
            if exact:
                break
        return best_score, best_question, best_exact

    def probe(self, question: str) -> QAMatch | None:
        """Best candidate above the relevance floor, regardless of confidence."""
        query = (question or "").strip()
        query_norm = normalize_text(query)
        if not query_norm:
            return None
        entries = self._knowledge.list_questions()
        if not entries:
            return None
        query_vector = self._embedder.embed_one(query_norm)
        query_tokens = _tokens(query_norm)
        language = detect_language(query)

        scored: list[tuple[float, str, bool, KnowledgeEntry]] = []
        document_cache: dict[str, bool] = {}
        for entry in entries:
            if not self._knowledge.is_entry_verified(entry, document_cache):
                continue
            score, matched, exact = self._score_entry(
                entry, query_norm, query_vector, query_tokens
            )
            if score > 0.0:
                scored.append((score, matched, exact, entry))
        if not scored:
            return None
        scored.sort(key=lambda item: item[0], reverse=True)
        best_score, matched_question, exact, entry = scored[0]
        if not exact and len(scored) > 1:
            if best_score - scored[1][0] < _AMBIGUITY_MARGIN:
                best_score = max(0.0, best_score - _AMBIGUITY_PENALTY)
        if not exact and best_score < MIN_CANDIDATE_SCORE:
            return None
        return QAMatch(
            entry=entry,
            confidence=min(1.0, best_score),
            matched_question=matched_question or entry.title,
            language=language,
            exact=exact,
        )

    def match(self, question: str) -> QAMatch | None:
        """Return a match only when confidence clears the configured threshold."""
        candidate = self.probe(question)
        if candidate is None or candidate.confidence < self.threshold:
            return None
        return candidate

    def is_confident(self, candidate: QAMatch | None) -> bool:
        return candidate is not None and candidate.confidence >= self.threshold

    # -- management search -------------------------------------------------
    @staticmethod
    def _haystack(entry: KnowledgeEntry) -> str:
        parts = [
            entry.title,
            entry.content,
            *entry.alternative_questions,
            *entry.tags,
            entry.category,
        ]
        return normalize_text(" ".join(parts))

    @staticmethod
    def _snippet(entry: KnowledgeEntry) -> str:
        compact = " ".join(entry.content.split())
        return compact[:260]

    def search(
        self,
        query: str = "",
        category: str = "",
        language: str = "",
        difficulty: str = "",
        limit: int = 200,
    ) -> list[KnowledgeHit]:
        entries: Iterable[KnowledgeEntry] = self._knowledge.list_questions()
        filtered = [
            entry
            for entry in entries
            if (not category or entry.category == category)
            and (not language or entry.language == language)
            and (not difficulty or entry.difficulty == difficulty)
        ]
        text = (query or "").strip()
        if not text:
            return [
                KnowledgeHit(entry=entry, score=0.0, snippet=self._snippet(entry))
                for entry in filtered[: max(1, limit)]
            ]

        query_norm = normalize_text(text)
        query_vector = self._embedder.embed_one(query_norm)
        query_tokens = _tokens(query_norm)
        results: list[tuple[float, KnowledgeEntry]] = []
        for entry in filtered:
            haystack = self._haystack(entry)
            if not haystack:
                continue
            semantic = max(
                0.0, _cosine(query_vector, self._embedder.embed_one(haystack))
            )
            score, _matched, _exact = self._score_entry(
                entry, query_norm, query_vector, query_tokens
            )
            contains = query_norm in haystack
            best = max(score, semantic)
            if contains:
                best = max(best, 0.45)
            if contains or best >= MIN_CANDIDATE_SCORE:
                results.append((best, entry))
        results.sort(
            key=lambda item: (item[0], item[1].updated_at), reverse=True
        )
        return [
            KnowledgeHit(entry=entry, score=min(1.0, score), snippet=self._snippet(entry))
            for score, entry in results[: max(1, limit)]
        ]

    # -- import / export ---------------------------------------------------
    @staticmethod
    def _entry_payload(entry: KnowledgeEntry) -> dict[str, Any]:
        return {
            "question": entry.title,
            "answer": entry.content,
            "alternative_questions": list(entry.alternative_questions),
            "category": entry.category,
            "keywords": list(entry.tags),
            "language": entry.language,
            "difficulty": entry.difficulty,
        }

    def export_payload(self) -> list[dict[str, Any]]:
        return [self._entry_payload(entry) for entry in self._knowledge.list_questions()]

    def export_file(self, path: Path) -> int:
        entries = self.export_payload()
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.suffix.lower() == ".csv":
            with target.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "question",
                        "answer",
                        "alternative_questions",
                        "category",
                        "keywords",
                        "language",
                        "difficulty",
                    ],
                )
                writer.writeheader()
                for item in entries:
                    row = dict(item)
                    row["alternative_questions"] = " | ".join(
                        item["alternative_questions"]
                    )
                    row["keywords"] = ", ".join(item["keywords"])
                    writer.writerow(row)
        else:
            target.write_text(
                json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        return len(entries)

    def import_file(self, path: Path) -> ImportResult:
        source = Path(path)
        try:
            if source.suffix.lower() == ".csv":
                with source.open("r", encoding="utf-8-sig", newline="") as handle:
                    items = list(csv.DictReader(handle))
            else:
                payload = json.loads(source.read_text(encoding="utf-8"))
                if isinstance(payload, dict):
                    payload = payload.get("entries", payload.get("questions", []))
                if not isinstance(payload, list):
                    raise ValidationError("The import file does not contain a list.")
                items = payload
        except ValidationError:
            raise
        except (OSError, ValueError, csv.Error) as exc:
            raise ValidationError(f"Could not read the import file: {exc}") from exc
        return self.import_entries(items)

    def import_entries(self, items: Iterable[Any]) -> ImportResult:
        result = ImportResult()
        for raw in items:
            try:
                item = self._coerce_item(raw)
                self._knowledge.create_entry(
                    category=item["category"],
                    title=item["question"],
                    content=item["answer"],
                    tags=item["keywords"],
                    alternative_questions=item["alternative_questions"],
                    language=item["language"],
                    difficulty=item["difficulty"],
                )
            except DuplicateQuestionError:
                result.skipped += 1
            except (ValidationError, KeyError, TypeError) as exc:
                result.skipped += 1
                message = str(exc) or exc.__class__.__name__
                result.errors.append(message)
            else:
                result.created += 1
        logger.info(
            "Q&A import finished: %d created, %d skipped", result.created, result.skipped
        )
        return result

    @staticmethod
    def _split_list(value: Any, separator: str = "|") -> list[str]:
        if value is None:
            return []
        if isinstance(value, list):
            return [str(item) for item in value]
        text = str(value).strip()
        if not text:
            return []
        if separator and separator in text:
            return [part.strip() for part in text.split(separator) if part.strip()]
        return [line.strip() for line in text.splitlines() if line.strip()]

    @classmethod
    def _coerce_item(cls, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise ValidationError("Each imported answer must be an object.")
        question = str(raw.get("question") or raw.get("title") or "").strip()
        answer = str(raw.get("answer") or raw.get("content") or "").strip()
        if not question or not answer:
            raise ValidationError("Each imported answer needs a question and an answer.")
        alternatives = cls._split_list(
            raw.get("alternative_questions", raw.get("alternatives"))
        )
        alternatives = clean_questions(alternatives)
        keywords = raw.get("keywords", raw.get("tags", []))
        if isinstance(keywords, str):
            keywords = keywords.split(",")
        elif not isinstance(keywords, list):
            keywords = []
        category = str(raw.get("category") or "hr_questions").strip()
        difficulty = str(raw.get("difficulty") or "intermediate").strip().lower()
        if difficulty not in QA_DIFFICULTIES:
            difficulty = "intermediate"
        language = str(raw.get("language") or "").strip().lower()
        if language not in SUPPORTED_LANGUAGES:
            language = ""
        return {
            "question": question,
            "answer": answer,
            "alternative_questions": alternatives,
            "category": category,
            "keywords": [str(item).strip() for item in keywords if str(item).strip()],
            "language": language,
            "difficulty": difficulty,
        }
