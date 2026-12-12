"""SQLite connections, transactions and initial schema."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

APPEAL_COLUMNS = {
    "applicant_email": "TEXT",
    "needs_review": "INTEGER NOT NULL DEFAULT 0",
    "author_role": "TEXT NOT NULL DEFAULT 'student'",
    "channel": "TEXT NOT NULL DEFAULT 'web_form'",
    "data_origin": "TEXT NOT NULL DEFAULT 'live_intake'",
}
INCIDENT_COLUMNS = {
    "assigned_to_id": "TEXT",
    "assigned_to_name": "TEXT",
    "assigned_at": "TEXT",
    "claim_expires_at": "TEXT",
    "resolved_at": "TEXT",
    "resolved_by_id": "TEXT",
    "resolved_by_name": "TEXT",
    "resolution_summary": "TEXT",
    "complexity_level": "TEXT CHECK (complexity_level IN ('low', 'medium', 'high'))",
    "resolution_notification_id": "INTEGER",
    "post_close_questions": "TEXT NOT NULL DEFAULT '[]'",
    "previous_incident_id": "INTEGER REFERENCES incidents(id)",
    "is_possible_recurrence": "INTEGER NOT NULL DEFAULT 0",
    "executive_owner_role": "TEXT CHECK (executive_owner_role IN ('director', 'vice_rector', 'rector'))",
    "clarification_note": "TEXT",
    "topic": "TEXT NOT NULL DEFAULT 'general'",
    "related_department_ids": "TEXT NOT NULL DEFAULT '[]'",
    "related_units_note": "TEXT NOT NULL DEFAULT ''",
    "route_source_url": "TEXT NOT NULL DEFAULT ''",
    "route_is_conditional": "INTEGER NOT NULL DEFAULT 0",
    "route_verification_note": "TEXT NOT NULL DEFAULT ''",
    "recurrence_label": "TEXT",
    "is_recurring_wave": "INTEGER NOT NULL DEFAULT 0",
}
OUTBOX_COLUMNS = {"staff_only": "INTEGER NOT NULL DEFAULT 0"}
STAFF_SESSION_COLUMNS = {"building_scope": "TEXT"}
LEGACY_DEPARTMENT_IDS = (
    "it_service", "tech_ops", "academic_office", "student_services", "facilities",
    "science_dept", "ethics_control", "safety_security",
)
OFFICIAL_DEPARTMENT_IDS = frozenset(f"D{number:02}" for number in range(1, 15))


def _column_definitions(columns):
    return ",\n    ".join(f"{name} {definition}" for name, definition in columns.items())


def upsert_departments(db, departments):
    db.executemany(
        """
        INSERT INTO departments (id, name, data) VALUES (?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET name = excluded.name, data = excluded.data
        """,
        ((d.id, d.name, d.model_dump_json()) for d in departments),
    )


SCHEMA = f"""
CREATE TABLE IF NOT EXISTS departments (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assistant_resolutions (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    topic TEXT,
    doc_id TEXT
);
CREATE TABLE IF NOT EXISTS filtered_requests (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    redacted_text TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('reject_noise', 'reject_offtopic')),
    reason_code TEXT NOT NULL,
    channel TEXT NOT NULL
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
    clarification_answer TEXT,
    {_column_definitions(APPEAL_COLUMNS)}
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
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    {_column_definitions(INCIDENT_COLUMNS)}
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
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    {_column_definitions(OUTBOX_COLUMNS)}
);
CREATE INDEX IF NOT EXISTS notifications_outbox_incident ON notifications_outbox(incident_id, id);
CREATE TABLE IF NOT EXISTS staff_sessions (
    token_digest TEXT PRIMARY KEY,
    profile TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    is_demo_session INTEGER NOT NULL DEFAULT 1,
    {_column_definitions(STAFF_SESSION_COLUMNS)}
);
CREATE TABLE IF NOT EXISTS case_help_requests (
    id INTEGER PRIMARY KEY,
    incident_id INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    requested_by_id TEXT NOT NULL,
    requested_by_name TEXT NOT NULL,
    target_department_id TEXT NOT NULL,
    note TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS case_help_incident ON case_help_requests(incident_id, status);
CREATE INDEX IF NOT EXISTS case_help_target ON case_help_requests(target_department_id, status);
CREATE TABLE IF NOT EXISTS case_post_close_answers (
    incident_id INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    question_id TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    PRIMARY KEY (incident_id, question_id)
);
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
        self.data_dir = data_dir
        self.load_departments = load_departments
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
        finally:
            connection.close()

        with self.transaction(write=True) as db:
            for table, columns in (
                ("appeals", APPEAL_COLUMNS), ("incidents", INCIDENT_COLUMNS), ("notifications_outbox", OUTBOX_COLUMNS),
                ("staff_sessions", STAFF_SESSION_COLUMNS),
            ):
                existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
                for name, definition in columns.items():
                    if name not in existing:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
                        if name == "claim_expires_at":
                            db.execute("""
                                UPDATE incidents SET claim_expires_at = strftime('%Y-%m-%dT%H:%M:%fZ',
                                    assigned_at, CASE WHEN is_safety_critical = 1 OR priority = 'critical'
                                                     THEN '+20 minutes' ELSE '+30 minutes' END)
                                WHERE assigned_to_id IS NOT NULL AND status IN ('in_progress', 'verification')
                            """)

            departments = self.seed_departments()
            if OFFICIAL_DEPARTMENT_IDS.issubset(d.id for d in departments):
                placeholders = ", ".join("?" for _ in LEGACY_DEPARTMENT_IDS)
                db.execute(
                    f"""
                    DELETE FROM departments WHERE id IN ({placeholders})
                      AND NOT EXISTS (
                          SELECT 1 FROM incidents WHERE recommended_department_id = departments.id
                      )
                    """,
                    LEGACY_DEPARTMENT_IDS,
                )
            upsert_departments(db, departments)

            kb_path = data_dir / "kb_regulations.json"
            if kb_path.exists():
                docs = json.loads(kb_path.read_text(encoding="utf-8"))
                db.executemany(
                    """
                    INSERT INTO kb_docs (doc_id, data) VALUES (?, ?)
                    ON CONFLICT(doc_id) DO UPDATE SET data = excluded.data
                    """,
                    ((doc["doc_id"], json.dumps(doc, ensure_ascii=False)) for doc in docs),
                )

    def seed_departments(self):
        path = self.data_dir / "departments.csv"
        return self.load_departments(path) if path.is_file() else []
