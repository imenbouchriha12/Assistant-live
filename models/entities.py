"""Immutable-ish dataclasses mirroring database rows."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

_QUESTION_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_WHITESPACE = re.compile(r"\s+", re.UNICODE)


def new_id() -> str:
    return uuid.uuid4().hex


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_question(text: str) -> str:
    """Canonical form used for exact duplicate-question detection."""
    cleaned = _QUESTION_PUNCT.sub(" ", (text or "").casefold())
    return _WHITESPACE.sub(" ", cleaned).strip()


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


@dataclass(slots=True)
class Session:
    id: str
    title: str
    language: str = "en"
    role_title: str = ""
    company: str = ""
    created_at: str = ""
    updated_at: str = ""
    messages_count: int = 0

    @classmethod
    def from_row(cls, row: Any) -> "Session":
        return cls(
            id=row["id"],
            title=row["title"],
            language=_row_get(row, "language", "en"),
            role_title=_row_get(row, "role_title", ""),
            company=_row_get(row, "company", ""),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            messages_count=_row_get(row, "messages_count", 0) or 0,
        )


@dataclass(slots=True)
class Message:
    id: str
    session_id: str
    role: str
    content: str
    created_at: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "Message":
        try:
            meta = json.loads(row["meta"] or "{}")
        except (ValueError, TypeError):
            meta = {}
        return cls(
            id=row["id"],
            session_id=row["session_id"],
            role=row["role"],
            content=row["content"],
            created_at=row["created_at"],
            meta=meta if isinstance(meta, dict) else {},
        )


@dataclass(slots=True)
class Transcript:
    id: str
    session_id: str
    text: str
    source: str = "microphone"
    speaker: int | None = None
    created_at: str = ""

    @classmethod
    def from_row(cls, row: Any) -> "Transcript":
        return cls(
            id=row["id"],
            session_id=row["session_id"],
            text=row["text"],
            source=_row_get(row, "source", "microphone"),
            speaker=_row_get(row, "speaker"),
            created_at=row["created_at"],
        )


@dataclass(slots=True)
class Document:
    id: str
    filename: str
    path: str
    kind: str
    size: int = 0
    chunks: int = 0
    status: str = "pending"
    error: str = ""
    verified: bool = True
    created_at: str = ""

    @classmethod
    def from_row(cls, row: Any) -> "Document":
        return cls(
            id=row["id"],
            filename=row["filename"],
            path=row["path"],
            kind=row["kind"],
            size=_row_get(row, "size", 0) or 0,
            chunks=_row_get(row, "chunks", 0) or 0,
            status=_row_get(row, "status", "pending"),
            error=_row_get(row, "error", "") or "",
            verified=bool(_row_get(row, "verified", 1)),
            created_at=row["created_at"],
        )


@dataclass(slots=True)
class KnowledgeEntry:
    id: str
    category: str
    title: str
    content: str
    kind: str = "fact"
    tags: list[str] = field(default_factory=list)
    alternative_questions: list[str] = field(default_factory=list)
    language: str = ""
    difficulty: str = "intermediate"
    source_type: str = "manual"
    source_name: str = ""
    source_url: str = ""
    source_document_id: str | None = None
    chunks: int = 0
    question_key: str = ""
    meta: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""

    @property
    def is_question(self) -> bool:
        return self.kind == "qa"

    @classmethod
    def from_row(cls, row: Any) -> "KnowledgeEntry":
        try:
            tags = json.loads(row["tags"] or "[]")
        except (ValueError, TypeError):
            tags = []
        try:
            alternatives = json.loads(_row_get(row, "alternative_questions", "[]") or "[]")
        except (ValueError, TypeError):
            alternatives = []
        try:
            meta = json.loads(row["meta"] or "{}")
        except (ValueError, TypeError):
            meta = {}
        return cls(
            id=row["id"],
            category=row["category"],
            title=row["title"],
            content=row["content"],
            kind=_row_get(row, "kind", "fact") or "fact",
            tags=tags if isinstance(tags, list) else [],
            alternative_questions=(
                [str(item) for item in alternatives if str(item).strip()]
                if isinstance(alternatives, list)
                else []
            ),
            language=_row_get(row, "language", "") or "",
            difficulty=_row_get(row, "difficulty", "intermediate") or "intermediate",
            source_type=_row_get(row, "source_type", "manual") or "manual",
            source_name=_row_get(row, "source_name", "") or "",
            source_url=_row_get(row, "source_url", "") or "",
            source_document_id=_row_get(row, "source_document_id"),
            chunks=_row_get(row, "chunks", 0) or 0,
            question_key=_row_get(row, "question_key", "") or "",
            meta=meta if isinstance(meta, dict) else {},
            created_at=row["created_at"],
            updated_at=_row_get(row, "updated_at", "") or row["created_at"],
        )


@dataclass(slots=True)
class KnowledgeHit:
    entry: KnowledgeEntry
    score: float
    snippet: str


@dataclass(slots=True)
class RetrievedChunk:
    document_id: str
    filename: str
    text: str
    score: float
    entry_id: str = ""
    title: str = ""
    category: str = ""
    kind: str = "fact"
    source_type: str = ""
    source_url: str = ""


@dataclass(slots=True)
class ChatTurn:
    role: str
    content: str


@dataclass(slots=True)
class SimulationRun:
    id: str
    mode: str
    language: str
    role_title: str = ""
    company: str = ""
    question_limit: int = 6
    status: str = "active"
    report: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
    turn_count: int = 0
    average_score: float = 0.0

    @property
    def completed(self) -> bool:
        return self.status == "completed"

    @classmethod
    def from_row(cls, row: Any) -> "SimulationRun":
        try:
            report = json.loads(_row_get(row, "report", "{}") or "{}")
        except (ValueError, TypeError):
            report = {}
        return cls(
            id=row["id"],
            mode=row["mode"],
            language=_row_get(row, "language", "en") or "en",
            role_title=_row_get(row, "role_title", "") or "",
            company=_row_get(row, "company", "") or "",
            question_limit=int(_row_get(row, "question_limit", 6) or 6),
            status=_row_get(row, "status", "active") or "active",
            report=report if isinstance(report, dict) else {},
            created_at=row["created_at"],
            updated_at=_row_get(row, "updated_at", "") or row["created_at"],
            turn_count=int(_row_get(row, "turn_count", 0) or 0),
            average_score=float(_row_get(row, "average_score", 0.0) or 0.0),
        )


@dataclass(slots=True)
class SimulationTurn:
    id: str
    run_id: str
    position: int
    question: str
    answer: str
    answer_source: str = "keyboard"
    relevance: int = 0
    clarity: int = 0
    technical: int = 0
    communication: int = 0
    feedback: str = ""
    improved_answer: str = ""
    missing_information: list[str] = field(default_factory=list)
    strengths: list[str] = field(default_factory=list)
    saved_entry_id: str = ""
    created_at: str = ""

    @property
    def overall(self) -> int:
        return round((self.relevance + self.clarity + self.technical + self.communication) / 4)

    @classmethod
    def from_row(cls, row: Any) -> "SimulationTurn":
        def _items(key: str) -> list[str]:
            try:
                value = json.loads(_row_get(row, key, "[]") or "[]")
            except (ValueError, TypeError):
                value = []
            return [str(item) for item in value if str(item).strip()] if isinstance(value, list) else []

        return cls(
            id=row["id"],
            run_id=row["run_id"],
            position=int(_row_get(row, "position", 0) or 0),
            question=row["question"],
            answer=row["answer"],
            answer_source=_row_get(row, "answer_source", "keyboard") or "keyboard",
            relevance=int(_row_get(row, "relevance", 0) or 0),
            clarity=int(_row_get(row, "clarity", 0) or 0),
            technical=int(_row_get(row, "technical", 0) or 0),
            communication=int(_row_get(row, "communication", 0) or 0),
            feedback=_row_get(row, "feedback", "") or "",
            improved_answer=_row_get(row, "improved_answer", "") or "",
            missing_information=_items("missing_information"),
            strengths=_items("strengths"),
            saved_entry_id=_row_get(row, "saved_entry_id", "") or "",
            created_at=row["created_at"],
        )
