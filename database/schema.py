"""Schema definition and versioned initialisation."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from database.connection import Database

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 6

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    id            TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    language      TEXT NOT NULL DEFAULT 'en',
    role_title    TEXT NOT NULL DEFAULT '',
    company       TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id          TEXT PRIMARY KEY,
    session_id  TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role        TEXT NOT NULL,
    content     TEXT NOT NULL,
    meta        TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session
    ON messages(session_id, created_at);

CREATE TABLE IF NOT EXISTS transcripts (
    id          TEXT PRIMARY KEY,
    session_id  TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    text        TEXT NOT NULL,
    source      TEXT NOT NULL DEFAULT 'microphone',
    speaker     INTEGER,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_transcripts_session
    ON transcripts(session_id, created_at);

CREATE TABLE IF NOT EXISTS documents (
    id          TEXT PRIMARY KEY,
    filename    TEXT NOT NULL,
    path        TEXT NOT NULL,
    kind        TEXT NOT NULL,
    size        INTEGER NOT NULL DEFAULT 0,
    chunks      INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'pending',
    error       TEXT NOT NULL DEFAULT '',
    verified    INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_created
    ON documents(created_at DESC);

CREATE TABLE IF NOT EXISTS knowledge_entries (
    id                  TEXT PRIMARY KEY,
    category            TEXT NOT NULL,
    kind                TEXT NOT NULL DEFAULT 'fact',
    title               TEXT NOT NULL,
    content             TEXT NOT NULL,
    tags                TEXT NOT NULL DEFAULT '[]',
    alternative_questions TEXT NOT NULL DEFAULT '[]',
    language            TEXT NOT NULL DEFAULT '',
    difficulty          TEXT NOT NULL DEFAULT 'intermediate',
    source_type         TEXT NOT NULL DEFAULT 'manual',
    source_name         TEXT NOT NULL DEFAULT '',
    source_url          TEXT NOT NULL DEFAULT '',
    source_document_id  TEXT REFERENCES documents(id) ON DELETE CASCADE,
    chunks              INTEGER NOT NULL DEFAULT 0,
    question_key        TEXT NOT NULL DEFAULT '',
    meta                TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entries_category
    ON knowledge_entries(category, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_entries_document
    ON knowledge_entries(source_document_id);
CREATE INDEX IF NOT EXISTS idx_entries_question
    ON knowledge_entries(question_key);

CREATE TABLE IF NOT EXISTS simulation_runs (
    id              TEXT PRIMARY KEY,
    mode            TEXT NOT NULL,
    language        TEXT NOT NULL DEFAULT 'en',
    role_title      TEXT NOT NULL DEFAULT '',
    company         TEXT NOT NULL DEFAULT '',
    question_limit  INTEGER NOT NULL DEFAULT 6,
    status          TEXT NOT NULL DEFAULT 'active',
    report          TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_simulation_runs_created
    ON simulation_runs(created_at DESC);

CREATE TABLE IF NOT EXISTS simulation_turns (
    id                  TEXT PRIMARY KEY,
    run_id              TEXT NOT NULL REFERENCES simulation_runs(id) ON DELETE CASCADE,
    position            INTEGER NOT NULL,
    question            TEXT NOT NULL,
    answer              TEXT NOT NULL,
    answer_source       TEXT NOT NULL DEFAULT 'keyboard',
    relevance           INTEGER NOT NULL DEFAULT 0,
    clarity             INTEGER NOT NULL DEFAULT 0,
    technical           INTEGER NOT NULL DEFAULT 0,
    communication       INTEGER NOT NULL DEFAULT 0,
    feedback            TEXT NOT NULL DEFAULT '',
    improved_answer     TEXT NOT NULL DEFAULT '',
    missing_information TEXT NOT NULL DEFAULT '[]',
    strengths           TEXT NOT NULL DEFAULT '[]',
    saved_entry_id      TEXT NOT NULL DEFAULT '',
    created_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_simulation_turns_run
    ON simulation_turns(run_id, position);
"""


def initialize_schema(db: "Database") -> None:
    conn = db.connection()
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version >= SCHEMA_VERSION:
        return
    logger.info("Initialising database schema (from v%s to v%s)", version, SCHEMA_VERSION)
    with db.transaction() as tx:
        tx.executescript(SCHEMA_SQL)
        if version < 3:
            columns = {row[1] for row in tx.execute("PRAGMA table_info(knowledge_entries)")}
            additions = {
                "alternative_questions": "TEXT NOT NULL DEFAULT '[]'",
                "language": "TEXT NOT NULL DEFAULT ''",
                "difficulty": "TEXT NOT NULL DEFAULT 'intermediate'",
            }
            for column, ddl in additions.items():
                if column not in columns:
                    tx.execute(
                        f"ALTER TABLE knowledge_entries ADD COLUMN {column} {ddl}"
                    )
        if version < 4:
            columns = {row[1] for row in tx.execute("PRAGMA table_info(transcripts)")}
            if "speaker" not in columns:
                tx.execute("ALTER TABLE transcripts ADD COLUMN speaker INTEGER")
        if version < 6:
            columns = {row[1] for row in tx.execute("PRAGMA table_info(documents)")}
            if "verified" not in columns:
                tx.execute(
                    "ALTER TABLE documents ADD COLUMN verified INTEGER NOT NULL DEFAULT 1"
                )
        tx.execute(
            "CREATE INDEX IF NOT EXISTS idx_entries_language "
            "ON knowledge_entries(language)"
        )
        tx.execute(f"PRAGMA user_version = {int(SCHEMA_VERSION)}")
