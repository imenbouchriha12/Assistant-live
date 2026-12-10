"""Repository layer: all SQL lives here, parameterised and typed."""

from __future__ import annotations

import json
import logging
from typing import Any, Iterable

from database.connection import Database
from models.entities import (
    Document,
    KnowledgeEntry,
    Message,
    Session,
    SimulationRun,
    SimulationTurn,
    Transcript,
    new_id,
    normalize_question,
    utc_now_iso,
)
from models.enums import DocumentStatus, MessageRole

logger = logging.getLogger(__name__)


def clean_tags(tags: Iterable[str] | str | None) -> list[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        tags = tags.split(",")
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        text = str(raw).strip()[:40]
        key = text.casefold()
        if not text or key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
        if len(cleaned) >= 12:
            break
    return cleaned


def clean_questions(items: Iterable[str] | str | None) -> list[str]:
    if items is None:
        return []
    if isinstance(items, str):
        items = items.splitlines()
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in items:
        text = " ".join(str(raw).split())[:400]
        key = text.casefold()
        if not text or key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
        if len(cleaned) >= 20:
            break
    return cleaned


class SessionRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create(
        self,
        title: str,
        language: str = "en",
        role_title: str = "",
        company: str = "",
    ) -> Session:
        now = utc_now_iso()
        session = Session(
            id=new_id(),
            title=title.strip(),
            language=language,
            role_title=role_title,
            company=company,
            created_at=now,
            updated_at=now,
        )
        with self._db.transaction() as tx:
            tx.execute(
                "INSERT INTO sessions (id, title, language, role_title, company,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    session.id,
                    session.title,
                    session.language,
                    session.role_title,
                    session.company,
                    session.created_at,
                    session.updated_at,
                ),
            )
        return session

    def get(self, session_id: str) -> Session | None:
        row = self._db.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id)"
            " AS messages_count FROM sessions s WHERE s.id = ?",
            (session_id,),
        ).fetchone()
        return Session.from_row(row) if row else None

    def list(self, search: str = "", limit: int = 100, offset: int = 0) -> list[Session]:
        params: list[Any] = []
        where = ""
        if search.strip():
            where = "WHERE s.title LIKE ? OR s.company LIKE ? OR s.role_title LIKE ?"
            needle = f"%{search.strip()}%"
            params.extend([needle, needle, needle])
        params.extend([limit, offset])
        rows = self._db.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id)"
            " AS messages_count FROM sessions s "
            f"{where} ORDER BY s.updated_at DESC LIMIT ? OFFSET ?",
            tuple(params),
        ).fetchall()
        return [Session.from_row(row) for row in rows]

    def touch(self, session_id: str) -> None:
        with self._db.transaction() as tx:
            tx.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?", (utc_now_iso(), session_id)
            )

    def rename(self, session_id: str, title: str) -> None:
        with self._db.transaction() as tx:
            tx.execute(
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                (title.strip() or "New session", utc_now_iso(), session_id),
            )

    def update(self, session_id: str, **fields: Any) -> None:
        allowed = {"title", "language", "role_title", "company"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        assignments = ", ".join(f"{key} = ?" for key in updates)
        with self._db.transaction() as tx:
            tx.execute(
                f"UPDATE sessions SET {assignments}, updated_at = ? WHERE id = ?",
                (*updates.values(), utc_now_iso(), session_id),
            )

    def delete(self, session_id: str) -> None:
        with self._db.transaction() as tx:
            tx.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def count(self) -> int:
        row = self._db.execute("SELECT COUNT(*) AS n FROM sessions").fetchone()
        return int(row["n"])


class MessageRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(
        self,
        session_id: str,
        role: MessageRole | str,
        content: str,
        meta: dict[str, Any] | None = None,
    ) -> Message:
        role_value = role.value if isinstance(role, MessageRole) else str(role)
        message = Message(
            id=new_id(),
            session_id=session_id,
            role=role_value,
            content=content,
            created_at=utc_now_iso(),
            meta=meta or {},
        )
        with self._db.transaction() as tx:
            tx.execute(
                "INSERT INTO messages (id, session_id, role, content, meta, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    message.id,
                    message.session_id,
                    message.role,
                    message.content,
                    json.dumps(message.meta, ensure_ascii=False),
                    message.created_at,
                ),
            )
        return message

    def list_for_session(
        self, session_id: str, limit: int | None = None, ascending: bool = True
    ) -> list[Message]:
        order = "ASC" if ascending else "DESC"
        limit_sql = f" LIMIT {int(limit)}" if limit else ""
        rows = self._db.execute(
            f"SELECT * FROM messages WHERE session_id = ? ORDER BY created_at {order}, rowid {order}"
            f"{limit_sql}",
            (session_id,),
        ).fetchall()
        return [Message.from_row(row) for row in rows]

    def count_for_session(self, session_id: str) -> int:
        row = self._db.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE session_id = ?", (session_id,)
        ).fetchone()
        return int(row["n"])

    def clear(self, session_id: str) -> None:
        with self._db.transaction() as tx:
            tx.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))


class TranscriptRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(
        self,
        session_id: str,
        text: str,
        source: str = "microphone",
        speaker: int | None = None,
    ) -> Transcript:
        transcript = Transcript(
            id=new_id(),
            session_id=session_id,
            text=text,
            source=source,
            speaker=speaker,
            created_at=utc_now_iso(),
        )
        with self._db.transaction() as tx:
            tx.execute(
                "INSERT INTO transcripts (id, session_id, text, source, speaker, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    transcript.id,
                    transcript.session_id,
                    transcript.text,
                    transcript.source,
                    transcript.speaker,
                    transcript.created_at,
                ),
            )
        return transcript

    def list_for_session(self, session_id: str, limit: int | None = None) -> list[Transcript]:
        limit_sql = f" LIMIT {int(limit)}" if limit else ""
        rows = self._db.execute(
            "SELECT * FROM transcripts WHERE session_id = ? ORDER BY created_at ASC, rowid ASC"
            f"{limit_sql}",
            (session_id,),
        ).fetchall()
        return [Transcript.from_row(row) for row in rows]

    def clear(self, session_id: str) -> None:
        with self._db.transaction() as tx:
            tx.execute("DELETE FROM transcripts WHERE session_id = ?", (session_id,))


class DocumentRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(
        self,
        filename: str,
        path: str,
        kind: str,
        size: int = 0,
        verified: bool = True,
    ) -> Document:
        document = Document(
            id=new_id(),
            filename=filename,
            path=path,
            kind=kind,
            size=size,
            status=DocumentStatus.PENDING.value,
            verified=verified,
            created_at=utc_now_iso(),
        )
        with self._db.transaction() as tx:
            tx.execute(
                "INSERT INTO documents (id, filename, path, kind, size, chunks, status,"
                " error, verified, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    document.id,
                    document.filename,
                    document.path,
                    document.kind,
                    document.size,
                    0,
                    document.status,
                    "",
                    int(document.verified),
                    document.created_at,
                ),
            )
        return document

    def get(self, document_id: str) -> Document | None:
        row = self._db.execute(
            "SELECT * FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        return Document.from_row(row) if row else None

    def list_all(self) -> list[Document]:
        rows = self._db.execute(
            "SELECT * FROM documents ORDER BY created_at DESC"
        ).fetchall()
        return [Document.from_row(row) for row in rows]

    def set_verified(self, document_id: str, verified: bool) -> None:
        with self._db.transaction() as tx:
            tx.execute(
                "UPDATE documents SET verified = ? WHERE id = ?",
                (int(bool(verified)), document_id),
            )

    def set_status(
        self,
        document_id: str,
        status: DocumentStatus | str,
        chunks: int | None = None,
        error: str = "",
    ) -> None:
        status_value = status.value if isinstance(status, DocumentStatus) else str(status)
        with self._db.transaction() as tx:
            if chunks is None:
                tx.execute(
                    "UPDATE documents SET status = ?, error = ? WHERE id = ?",
                    (status_value, error, document_id),
                )
            else:
                tx.execute(
                    "UPDATE documents SET status = ?, chunks = ?, error = ? WHERE id = ?",
                    (status_value, chunks, error, document_id),
                )

    def delete(self, document_id: str) -> None:
        with self._db.transaction() as tx:
            tx.execute("DELETE FROM documents WHERE id = ?", (document_id,))

    def total_chunks(self) -> int:
        row = self._db.execute(
            "SELECT COALESCE(SUM(chunks), 0) AS n FROM documents WHERE status = ?",
            (DocumentStatus.INDEXED.value,),
        ).fetchone()
        return int(row["n"])

    def find_by_path(self, path: str) -> list[Document]:
        rows = self._db.execute(
            "SELECT * FROM documents WHERE path = ?", (path,)
        ).fetchall()
        return [Document.from_row(row) for row in rows]


class KnowledgeEntryRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create(
        self,
        *,
        category: str,
        title: str,
        content: str,
        kind: str = "fact",
        tags: Iterable[str] | str | None = None,
        alternative_questions: Iterable[str] | str | None = None,
        language: str = "",
        difficulty: str = "intermediate",
        source_type: str = "manual",
        source_name: str = "",
        source_url: str = "",
        source_document_id: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> KnowledgeEntry:
        now = utc_now_iso()
        clean = clean_tags(tags)
        alternatives = clean_questions(alternative_questions) if kind == "qa" else []
        entry = KnowledgeEntry(
            id=new_id(),
            category=category,
            title=title.strip(),
            content=content.strip(),
            kind=kind,
            tags=clean,
            alternative_questions=alternatives,
            language=language.strip() if kind == "qa" else "",
            difficulty=(difficulty.strip() or "intermediate") if kind == "qa" else "",
            source_type=source_type,
            source_name=source_name.strip(),
            source_url=source_url.strip(),
            source_document_id=source_document_id,
            question_key=normalize_question(title) if kind == "qa" else "",
            meta=meta or {},
            created_at=now,
            updated_at=now,
        )
        with self._db.transaction() as tx:
            tx.execute(
                "INSERT INTO knowledge_entries (id, category, kind, title, content, tags,"
                " alternative_questions, language, difficulty, source_type, source_name,"
                " source_url, source_document_id, chunks, question_key, meta, created_at,"
                " updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    entry.id,
                    entry.category,
                    entry.kind,
                    entry.title,
                    entry.content,
                    json.dumps(entry.tags, ensure_ascii=False),
                    json.dumps(entry.alternative_questions, ensure_ascii=False),
                    entry.language,
                    entry.difficulty,
                    entry.source_type,
                    entry.source_name,
                    entry.source_url,
                    entry.source_document_id,
                    0,
                    entry.question_key,
                    json.dumps(entry.meta, ensure_ascii=False),
                    entry.created_at,
                    entry.updated_at,
                ),
            )
        return entry

    def get(self, entry_id: str) -> KnowledgeEntry | None:
        row = self._db.execute(
            "SELECT * FROM knowledge_entries WHERE id = ?", (entry_id,)
        ).fetchone()
        return KnowledgeEntry.from_row(row) if row else None

    def list_all(
        self, category: str = "", limit: int = 500
    ) -> list[KnowledgeEntry]:
        params: list[Any] = []
        where = ""
        if category:
            where = "WHERE category = ?"
            params.append(category)
        params.append(max(1, int(limit)))
        rows = self._db.execute(
            f"SELECT * FROM knowledge_entries {where} ORDER BY updated_at DESC, rowid DESC"
            " LIMIT ?",
            tuple(params),
        ).fetchall()
        return [KnowledgeEntry.from_row(row) for row in rows]

    def list_questions(self, limit: int = 2000) -> list[KnowledgeEntry]:
        rows = self._db.execute(
            "SELECT * FROM knowledge_entries WHERE kind = 'qa'"
            " ORDER BY updated_at DESC, rowid DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        return [KnowledgeEntry.from_row(row) for row in rows]

    def update(
        self,
        entry_id: str,
        *,
        category: str,
        title: str,
        content: str,
        kind: str,
        tags: Iterable[str] | str | None,
        alternative_questions: Iterable[str] | str | None = None,
        language: str | None = None,
        difficulty: str | None = None,
        source_name: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> KnowledgeEntry | None:
        clean = clean_tags(tags)
        question_key = normalize_question(title) if kind == "qa" else ""
        if alternative_questions is None or language is None or difficulty is None:
            existing = self.get(entry_id)
            if existing is not None:
                if alternative_questions is None:
                    alternative_questions = existing.alternative_questions
                if language is None:
                    language = existing.language
                if difficulty is None:
                    difficulty = existing.difficulty
        alternatives = clean_questions(alternative_questions) if kind == "qa" else []
        updates: dict[str, Any] = {
            "category": category,
            "title": title.strip(),
            "content": content.strip(),
            "kind": kind,
            "tags": json.dumps(clean, ensure_ascii=False),
            "alternative_questions": json.dumps(alternatives, ensure_ascii=False),
            "language": (language or "").strip() if kind == "qa" else "",
            "difficulty": ((difficulty or "").strip() or "intermediate") if kind == "qa" else "",
            "question_key": question_key,
            "updated_at": utc_now_iso(),
        }
        if source_name is not None:
            updates["source_name"] = source_name.strip()
        if meta is not None:
            updates["meta"] = json.dumps(meta, ensure_ascii=False)
        assignments = ", ".join(f"{key} = ?" for key in updates)
        with self._db.transaction() as tx:
            tx.execute(
                f"UPDATE knowledge_entries SET {assignments} WHERE id = ?",
                (*updates.values(), entry_id),
            )
        return self.get(entry_id)

    def set_chunks(self, entry_id: str, chunks: int) -> None:
        with self._db.transaction() as tx:
            tx.execute(
                "UPDATE knowledge_entries SET chunks = ? WHERE id = ?",
                (max(0, int(chunks)), entry_id),
            )

    def set_meta(self, entry_id: str, meta: dict[str, Any]) -> None:
        with self._db.transaction() as tx:
            tx.execute(
                "UPDATE knowledge_entries SET meta = ?, updated_at = ? WHERE id = ?",
                (json.dumps(meta, ensure_ascii=False), utc_now_iso(), entry_id),
            )

    def delete(self, entry_id: str) -> None:
        with self._db.transaction() as tx:
            tx.execute("DELETE FROM knowledge_entries WHERE id = ?", (entry_id,))

    def delete_for_document(self, document_id: str) -> None:
        with self._db.transaction() as tx:
            tx.execute(
                "DELETE FROM knowledge_entries WHERE source_document_id = ?",
                (document_id,),
            )

    def list_for_document(self, document_id: str) -> list[KnowledgeEntry]:
        rows = self._db.execute(
            "SELECT * FROM knowledge_entries WHERE source_document_id = ?"
            " ORDER BY created_at ASC",
            (document_id,),
        ).fetchall()
        return [KnowledgeEntry.from_row(row) for row in rows]

    def count(self, category: str = "") -> int:
        if category:
            row = self._db.execute(
                "SELECT COUNT(*) AS n FROM knowledge_entries WHERE category = ?",
                (category,),
            ).fetchone()
        else:
            row = self._db.execute(
                "SELECT COUNT(*) AS n FROM knowledge_entries"
            ).fetchone()
        return int(row["n"])

    def count_for_document(self, document_id: str) -> int:
        row = self._db.execute(
            "SELECT COUNT(*) AS n FROM knowledge_entries WHERE source_document_id = ?",
            (document_id,),
        ).fetchone()
        return int(row["n"])

    def total_chunks(self) -> int:
        row = self._db.execute(
            "SELECT COALESCE(SUM(chunks), 0) AS n FROM knowledge_entries"
        ).fetchone()
        return int(row["n"])

    def find_by_question_key(
        self, question_key: str, exclude_id: str | None = None
    ) -> KnowledgeEntry | None:
        if not question_key:
            return None
        if exclude_id:
            row = self._db.execute(
                "SELECT * FROM knowledge_entries WHERE kind = 'qa'"
                " AND question_key = ? AND id <> ? LIMIT 1",
                (question_key, exclude_id),
            ).fetchone()
        else:
            row = self._db.execute(
                "SELECT * FROM knowledge_entries WHERE kind = 'qa'"
                " AND question_key = ? LIMIT 1",
                (question_key,),
            ).fetchone()
        return KnowledgeEntry.from_row(row) if row else None


class SimulationRepository:
    """Persistence for interview simulation runs, turns and final reports."""

    _RUN_SELECT = (
        "SELECT r.*,"
        " (SELECT COUNT(*) FROM simulation_turns t WHERE t.run_id = r.id)"
        " AS turn_count,"
        " (SELECT COALESCE(AVG((t.relevance + t.clarity + t.technical +"
        " t.communication) / 4.0), 0) FROM simulation_turns t WHERE t.run_id = r.id)"
        " AS average_score"
        " FROM simulation_runs r"
    )

    def __init__(self, db: Database) -> None:
        self._db = db

    def create(
        self,
        mode: str,
        language: str = "en",
        role_title: str = "",
        company: str = "",
        question_limit: int = 6,
    ) -> SimulationRun:
        now = utc_now_iso()
        run = SimulationRun(
            id=new_id(),
            mode=mode,
            language=language,
            role_title=role_title.strip(),
            company=company.strip(),
            question_limit=max(1, int(question_limit)),
            created_at=now,
            updated_at=now,
        )
        with self._db.transaction() as tx:
            tx.execute(
                "INSERT INTO simulation_runs (id, mode, language, role_title, company,"
                " question_limit, status, report, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'active', '{}', ?, ?)",
                (
                    run.id,
                    run.mode,
                    run.language,
                    run.role_title,
                    run.company,
                    run.question_limit,
                    run.created_at,
                    run.updated_at,
                ),
            )
        return run

    def get(self, run_id: str) -> SimulationRun | None:
        row = self._db.execute(
            f"{self._RUN_SELECT} WHERE r.id = ?", (run_id,)
        ).fetchone()
        return SimulationRun.from_row(row) if row else None

    def list(self, limit: int = 20) -> list[SimulationRun]:
        rows = self._db.execute(
            f"{self._RUN_SELECT} ORDER BY r.updated_at DESC, r.rowid DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        return [SimulationRun.from_row(row) for row in rows]

    def add_turn(
        self,
        run_id: str,
        *,
        position: int,
        question: str,
        answer: str,
        answer_source: str,
        relevance: int,
        clarity: int,
        technical: int,
        communication: int,
        feedback: str,
        improved_answer: str,
        missing_information: list[str] | None = None,
        strengths: list[str] | None = None,
        saved_entry_id: str = "",
    ) -> SimulationTurn:
        now = utc_now_iso()
        turn = SimulationTurn(
            id=new_id(),
            run_id=run_id,
            position=max(1, int(position)),
            question=question.strip(),
            answer=answer.strip(),
            answer_source=answer_source,
            relevance=max(0, min(100, int(relevance))),
            clarity=max(0, min(100, int(clarity))),
            technical=max(0, min(100, int(technical))),
            communication=max(0, min(100, int(communication))),
            feedback=feedback.strip(),
            improved_answer=improved_answer.strip(),
            missing_information=[str(item).strip() for item in (missing_information or []) if str(item).strip()],
            strengths=[str(item).strip() for item in (strengths or []) if str(item).strip()],
            saved_entry_id=saved_entry_id,
            created_at=now,
        )
        with self._db.transaction() as tx:
            tx.execute(
                "INSERT INTO simulation_turns (id, run_id, position, question, answer,"
                " answer_source, relevance, clarity, technical, communication, feedback,"
                " improved_answer, missing_information, strengths, saved_entry_id,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    turn.id,
                    turn.run_id,
                    turn.position,
                    turn.question,
                    turn.answer,
                    turn.answer_source,
                    turn.relevance,
                    turn.clarity,
                    turn.technical,
                    turn.communication,
                    turn.feedback,
                    turn.improved_answer,
                    json.dumps(turn.missing_information, ensure_ascii=False),
                    json.dumps(turn.strengths, ensure_ascii=False),
                    turn.saved_entry_id,
                    turn.created_at,
                ),
            )
            tx.execute(
                "UPDATE simulation_runs SET updated_at = ? WHERE id = ?",
                (now, run_id),
            )
        return turn

    def set_saved_entry(self, turn_id: str, entry_id: str) -> None:
        with self._db.transaction() as tx:
            tx.execute(
                "UPDATE simulation_turns SET saved_entry_id = ? WHERE id = ?",
                (entry_id, turn_id),
            )

    def list_turns(self, run_id: str) -> list[SimulationTurn]:
        rows = self._db.execute(
            "SELECT * FROM simulation_turns WHERE run_id = ?"
            " ORDER BY position ASC, rowid ASC",
            (run_id,),
        ).fetchall()
        return [SimulationTurn.from_row(row) for row in rows]

    def complete(self, run_id: str, report: dict[str, Any]) -> None:
        now = utc_now_iso()
        with self._db.transaction() as tx:
            tx.execute(
                "UPDATE simulation_runs SET status = 'completed', report = ?,"
                " updated_at = ? WHERE id = ?",
                (json.dumps(report, ensure_ascii=False), now, run_id),
            )

    def delete(self, run_id: str) -> None:
        with self._db.transaction() as tx:
            tx.execute("DELETE FROM simulation_runs WHERE id = ?", (run_id,))
