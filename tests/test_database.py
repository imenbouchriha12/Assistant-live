import sqlite3

import pytest

from database.connection import Database
from database.repositories import (
    DocumentRepository,
    KnowledgeEntryRepository,
    MessageRepository,
    SessionRepository,
    TranscriptRepository,
)
from models.enums import DocumentStatus, MessageRole


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    database.initialize()
    yield database
    database.close_all()


def test_schema_is_idempotent(tmp_path):
    database = Database(tmp_path / "a.db")
    database.initialize()
    database.initialize()
    assert database.execute("PRAGMA user_version").fetchone()[0] == 6
    columns = {
        row[1]
        for row in database.execute("PRAGMA table_info(knowledge_entries)").fetchall()
    }
    assert {"alternative_questions", "language", "difficulty"} <= columns
    transcript_columns = {
        row[1]
        for row in database.execute("PRAGMA table_info(transcripts)").fetchall()
    }
    assert "speaker" in transcript_columns
    document_columns = {
        row[1]
        for row in database.execute("PRAGMA table_info(documents)").fetchall()
    }
    assert "verified" in document_columns
    database.close_all()


def test_v5_documents_default_to_verified(tmp_path):
    path = tmp_path / "v5.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE documents (
            id          TEXT PRIMARY KEY,
            filename    TEXT NOT NULL,
            path        TEXT NOT NULL,
            kind        TEXT NOT NULL,
            size        INTEGER NOT NULL DEFAULT 0,
            chunks      INTEGER NOT NULL DEFAULT 0,
            status      TEXT NOT NULL DEFAULT 'pending',
            error       TEXT NOT NULL DEFAULT '',
            created_at  TEXT NOT NULL
        );
        INSERT INTO documents (id, filename, path, kind, created_at)
        VALUES ('doc-1', 'cv.pdf', 'C:/cv.pdf', 'pdf', '2024-01-01T00:00:00Z');
        PRAGMA user_version = 5;
        """
    )
    conn.commit()
    conn.close()

    database = Database(path)
    database.initialize()
    try:
        columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(documents)").fetchall()
        }
        assert "verified" in columns
        row = database.execute(
            "SELECT verified FROM documents WHERE id = 'doc-1'"
        ).fetchone()
        assert row["verified"] == 1
    finally:
        database.close_all()


def test_v2_database_migrates_without_losing_entries(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE knowledge_entries (
            id                  TEXT PRIMARY KEY,
            category            TEXT NOT NULL,
            kind                TEXT NOT NULL DEFAULT 'fact',
            title               TEXT NOT NULL,
            content             TEXT NOT NULL,
            tags                TEXT NOT NULL DEFAULT '[]',
            source_type         TEXT NOT NULL DEFAULT 'manual',
            source_name         TEXT NOT NULL DEFAULT '',
            source_url          TEXT NOT NULL DEFAULT '',
            source_document_id  TEXT,
            chunks              INTEGER NOT NULL DEFAULT 0,
            question_key        TEXT NOT NULL DEFAULT '',
            meta                TEXT NOT NULL DEFAULT '{}',
            created_at          TEXT NOT NULL,
            updated_at          TEXT NOT NULL
        );
        INSERT INTO knowledge_entries (
            id, category, kind, title, content, created_at, updated_at
        ) VALUES (
            'old-1', 'hr_questions', 'qa', 'Tell me about yourself.',
            'Existing answer.', '2024-01-01T00:00:00Z', '2024-01-01T00:00:00Z'
        );
        PRAGMA user_version = 2;
        """
    )
    conn.commit()
    conn.close()

    database = Database(path)
    database.initialize()
    try:
        assert database.execute("PRAGMA user_version").fetchone()[0] == 6
        row = database.execute(
            "SELECT title, alternative_questions, language, difficulty "
            "FROM knowledge_entries WHERE id = 'old-1'"
        ).fetchone()
        assert row["title"] == "Tell me about yourself."
        assert row["alternative_questions"] == "[]"
        assert row["language"] == ""
        assert row["difficulty"] == "intermediate"
        indexes = {
            item[1]
            for item in database.execute("PRAGMA index_list(knowledge_entries)")
        }
        assert "idx_entries_language" in indexes
    finally:
        database.close_all()


def test_session_crud_and_search(db):
    sessions = SessionRepository(db)
    created = sessions.create("Senior Python interview", language="fr", company="Acme")
    assert created.id
    fetched = sessions.get(created.id)
    assert fetched is not None
    assert fetched.title == "Senior Python interview"
    assert fetched.language == "fr"

    sessions.rename(created.id, "Renamed session")
    assert sessions.get(created.id).title == "Renamed session"
    assert len(sessions.list(search="Renamed")) == 1
    assert len(sessions.list(search="nothing-matches")) == 0

    sessions.delete(created.id)
    assert sessions.get(created.id) is None


def test_messages_are_cascaded(db):
    sessions = SessionRepository(db)
    messages = MessageRepository(db)
    transcripts = TranscriptRepository(db)

    session = sessions.create("Session")
    messages.add(session.id, MessageRole.USER, "Hello", {"source": "test"})
    messages.add(session.id, MessageRole.ASSISTANT, "Hi there")
    transcripts.add(session.id, "spoken words", speaker=2)

    rows = messages.list_for_session(session.id)
    assert [m.role for m in rows] == ["user", "assistant"]
    assert rows[0].meta == {"source": "test"}
    assert messages.count_for_session(session.id) == 2
    stored = transcripts.list_for_session(session.id)
    assert len(stored) == 1
    assert stored[0].speaker == 2

    sessions.delete(session.id)
    assert messages.list_for_session(session.id) == []
    assert transcripts.list_for_session(session.id) == []


def test_message_clear(db):
    sessions = SessionRepository(db)
    messages = MessageRepository(db)
    session = sessions.create("Session")
    messages.add(session.id, MessageRole.USER, "One")
    messages.clear(session.id)
    assert messages.count_for_session(session.id) == 0
    assert sessions.get(session.id) is not None


def test_document_status_and_totals(db):
    docs = DocumentRepository(db)
    doc = docs.add("cv.pdf", "C:/docs/cv.pdf", "pdf", 1200)
    assert doc.status == DocumentStatus.PENDING.value

    docs.set_status(doc.id, DocumentStatus.INDEXED, chunks=7)
    refreshed = docs.get(doc.id)
    assert refreshed.status == "indexed"
    assert refreshed.chunks == 7
    assert docs.total_chunks() == 7

    docs.set_status(doc.id, DocumentStatus.FAILED, error="parse error")
    assert docs.total_chunks() == 0

    assert len(docs.find_by_path("C:/docs/cv.pdf")) == 1
    docs.delete(doc.id)
    assert docs.get(doc.id) is None


def test_repository_update_whitelist(db):
    sessions = SessionRepository(db)
    session = sessions.create("Old", language="en")
    sessions.update(session.id, title="New", language="ar", malicious="ignored")
    refreshed = sessions.get(session.id)
    assert refreshed.title == "New"
    assert refreshed.language == "ar"


def test_knowledge_entry_repository(db):
    entries = KnowledgeEntryRepository(db)
    entry = entries.create(
        category="hr_questions",
        title="Tell me about yourself.",
        content="Python engineer with eight years of experience.",
        kind="qa",
        tags=["Python", "python", " Leadership "],
        source_type="manual",
        source_name="Tell me about yourself.",
    )
    assert entry.tags == ["Python", "Leadership"]
    assert entry.question_key == "tell me about yourself"
    assert entries.count() == 1
    assert entries.count("hr_questions") == 1

    entries.set_chunks(entry.id, 3)
    assert entries.total_chunks() == 3
    assert entries.list_all("hr_questions")[0].id == entry.id
    assert entries.find_by_question_key("tell me about yourself").id == entry.id

    updated = entries.update(
        entry.id,
        category="technical_questions",
        title="How do you design APIs?",
        content="Contract-first, versioned, observable.",
        kind="qa",
        tags="API, FastAPI",
    )
    assert updated.category == "technical_questions"
    assert updated.tags == ["API", "FastAPI"]
    assert updated.question_key == "how do you design apis"
    assert entries.find_by_question_key("tell me about yourself") is None

    assert entries.count_for_document("missing") == 0
    entries.delete(entry.id)
    assert entries.count() == 0
