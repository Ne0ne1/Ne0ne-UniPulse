"""SQLite connections, transactions and initial schema."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS departments (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS appeals (
    id INTEGER PRIMARY KEY,
    dedup_key TEXT NOT NULL UNIQUE,
    external_id TEXT NOT NULL UNIQUE,
    timestamp TEXT NOT NULL,
    text TEXT NOT NULL,
    redacted_text TEXT NOT NULL,
    pii_detected TEXT NOT NULL,
    building TEXT,
    room TEXT,
    category TEXT NOT NULL,
    intent_type TEXT NOT NULL,
    source TEXT NOT NULL,
    is_anonymous INTEGER NOT NULL,
    is_safety_critical INTEGER NOT NULL,
    is_sensitive_conflict INTEGER NOT NULL,
    clarification_answer TEXT
);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY,
    cluster_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    is_hypothesis INTEGER NOT NULL,
    category TEXT NOT NULL,
    intent_type TEXT NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'detected',
    is_safety_critical INTEGER NOT NULL,
    is_sensitive_conflict INTEGER NOT NULL,
    locked_by_human INTEGER NOT NULL DEFAULT 0,
    confidence REAL NOT NULL,
    needs_human_review INTEGER NOT NULL,
    building TEXT,
    room TEXT,
    time_window_label TEXT NOT NULL,
    summary TEXT NOT NULL,
    grouping_rationale TEXT NOT NULL,
    recommended_department_id TEXT NOT NULL REFERENCES departments(id),
    recommended_department_name TEXT NOT NULL,
    recommended_action TEXT NOT NULL,
    rag_sources TEXT NOT NULL,
    reopen_count INTEGER NOT NULL DEFAULT 0,
    superseded_by INTEGER REFERENCES incidents(id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE IF NOT EXISTS incident_appeals (
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    appeal_id INTEGER PRIMARY KEY REFERENCES appeals(id),
    link_reason TEXT NOT NULL,
    similarity_score REAL NOT NULL,
    is_disputed INTEGER NOT NULL,
    disputed_reason TEXT,
    clarification_question TEXT
);
CREATE INDEX IF NOT EXISTS incident_appeal_members ON incident_appeals(incident_id);
CREATE TABLE IF NOT EXISTS incident_events (
    id INTEGER PRIMARY KEY,
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    event_type TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    note TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS incident_event_history ON incident_events(incident_id);
CREATE TABLE IF NOT EXISTS notifications_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    channel TEXT NOT NULL DEFAULT 'email',
    recipient TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL,
    error_message TEXT,
    trigger_type TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS notifications_outbox_incident ON notifications_outbox(incident_id, id);
CREATE TABLE IF NOT EXISTS kb_docs (
    doc_id TEXT PRIMARY KEY, data TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def transaction(self, *, write: bool = False):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self, data_dir: Path, load_departments):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
        finally:
            connection.close()

        with self.transaction(write=True) as db:
            if not db.execute("SELECT 1 FROM departments LIMIT 1").fetchone():
                db.executemany(
                    "INSERT INTO departments (id, name, data) VALUES (?, ?, ?)",
                    (
                        (department.id, department.name, department.model_dump_json())
                        for department in load_departments(data_dir / "departments.csv")
                    ),
                )
            kb_path = data_dir / "kb_regulations.json"
            if kb_path.exists() and not db.execute("SELECT 1 FROM kb_docs LIMIT 1").fetchone():
                docs = json.loads(kb_path.read_text(encoding="utf-8"))
                db.executemany(
                    "INSERT INTO kb_docs (doc_id, data) VALUES (?, ?)",
                    ((doc["doc_id"], json.dumps(doc, ensure_ascii=False)) for doc in docs),
                )
