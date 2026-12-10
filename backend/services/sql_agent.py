"""Deterministic executive analytics over a restricted, read-only SQLite connection."""

import re
import sqlite3
from contextlib import closing
from pathlib import Path

from backend.core.normalizer import BUILDING_ALIASES

ROW_LIMIT = 25
_BLOCKED = re.compile(
    r"\b(?:insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|"
    r"reindex|analyze|load_extension|raw_text|redacted_text|clarification_answer|"
    r"text|body|recipient|title|summary|note|payload)\b",
    re.IGNORECASE,
)
_TRAILING_LIMIT = re.compile(r"\s+LIMIT\s+([0-9]+)\s*\Z", re.IGNORECASE)

# A building from a CSV or intake form can be arbitrary text. Publish official names
# and short numbered buildings, and group the remaining nonempty values together.
_OFFICIAL_BUILDINGS = ", ".join(
    "'" + name.replace("'", "''") + "'" for name in sorted({name for _, name in BUILDING_ALIASES})
)
_BUILDING = f"""
CASE
    WHEN building IN ({_OFFICIAL_BUILDINGS}) THEN building
    WHEN length(building) BETWEEN 8 AND 10 AND rtrim(building, '0123456789') = 'Корпус ' THEN building
    ELSE 'Другие корпуса'
END
"""
_SAFE_TITLE = """
CASE WHEN is_sensitive_conflict = 1
     THEN 'Чувствительное обращение (категория «Конфликт интересов»)'
     ELSE 'Проблема №' || id || ' · ' || category
END
"""
_ACTIVE_INCIDENTS = f"""
SELECT id, category, intent_type, priority, status, is_safety_critical,
       is_hypothesis, reopen_count,
       recommended_department_id AS department_id,
       recommended_department_name AS department_name,
       CASE WHEN trim(building) <> '' THEN {_BUILDING} END AS building,
       {_SAFE_TITLE} AS incident_label,
       (SELECT COUNT(*) FROM incident_appeals WHERE incident_id = i.id) AS appeal_count,
       EXISTS (SELECT 1 FROM incident_appeals WHERE incident_id = i.id AND is_disputed = 1)
           AS has_disputed_links
FROM incidents i WHERE superseded_by IS NULL
""".strip()
INCIDENTS = f"FROM (\n{_ACTIVE_INCIDENTS}\n) AS active"
REOPENED = "(reopen_count > 0 OR status = 'reopened')"
CRITICAL = "(priority = 'critical' OR is_safety_critical = 1)"

BY_CATEGORY = f"""
SELECT category, COUNT(*) AS incidents, SUM(appeal_count) AS appeals
{INCIDENTS}
GROUP BY category ORDER BY appeals DESC, category
"""
BY_DEPARTMENT = f"""
SELECT department_id, department_name, COUNT(*) AS incidents,
       SUM(appeal_count) AS appeals, SUM({CRITICAL}) AS critical
{INCIDENTS}
GROUP BY department_id, department_name ORDER BY appeals DESC, department_name, department_id
"""
BY_BUILDING = f"""
SELECT building, COUNT(*) AS incidents, SUM(appeal_count) AS appeals, SUM({CRITICAL}) AS critical
{INCIDENTS}
WHERE building IS NOT NULL GROUP BY building ORDER BY appeals DESC, building
"""
BY_INTENT = f"""
SELECT intent_type, COUNT(*) AS incidents, SUM(appeal_count) AS appeals
{INCIDENTS}
GROUP BY intent_type ORDER BY appeals DESC, intent_type
"""
ISSUES = f"""
SELECT id AS incident_id, incident_label, category, priority, status, reopen_count, appeal_count
{INCIDENTS}
"""
SLA_COUNTS = """
SELECT 'sla_escalation' AS metric, COUNT(*) AS total
FROM incident_events WHERE event_type = 'sla_escalation'
UNION ALL
SELECT 'email_' || trigger_type AS metric, COUNT(*) AS total
FROM notifications_outbox GROUP BY trigger_type
ORDER BY metric
"""

_ROUTES = (
    (("повтор", "после решено", "переоткр", "reopen", "after resolv"),
     ISSUES + f"WHERE {REOPENED} ORDER BY reopen_count DESC, appeal_count DESC, id",
     "Проблемы, открытые повторно"),
    (("корпус", "аудитор", "ауд ", "где больше", "building", "room"),
     BY_BUILDING, "Нагрузка по корпусам"),
    (("подраздел", "служб", "нагруз", "department"),
     BY_DEPARTMENT, "Нагрузка и критические проблемы по подразделениям"),
    (("faq", "справк", "задерж", "тип", "intent"),
     BY_INTENT, "Обращения по типам"),
    (("sla", "эскалац", "просроч", "письм", "писем", "email"),
     SLA_COUNTS, "Эскалации по SLA и письма по причинам отправки"),
    (("критич", "безопасн", "critical", "safety"),
     ISSUES + f"WHERE {CRITICAL} ORDER BY appeal_count DESC, id",
     "Критические проблемы и сигналы безопасности"),
)

# SQLite checks resolved column names, including quoted names and aliases. The
# regex alone cannot enforce which columns a SELECT, a wildcard or a join reads.
_ALLOWED_COLUMNS = {
    "incidents": frozenset({
        "id", "category", "intent_type", "priority", "status", "is_safety_critical",
        "is_hypothesis", "is_sensitive_conflict", "reopen_count", "building", "superseded_by",
        "recommended_department_id", "recommended_department_name",
    }),
    "incident_appeals": frozenset({"incident_id", "is_disputed"}),
    "incident_events": frozenset({"event_type"}),
    "notifications_outbox": frozenset({"trigger_type"}),
}
_ALLOWED_FUNCTIONS = frozenset({"count", "sum", "coalesce", "length", "trim", "rtrim"})


def validate_sql(sql: str) -> str:
    """Reject unsafe syntax and cap the result of the entire SELECT."""
    if (
        len(sql) > 8000
        or not re.match(r"\s*SELECT\b", sql, re.IGNORECASE)
        or any(marker in sql for marker in (";", "--", "/*", "*/", "\x00"))
        or _BLOCKED.search(sql)
    ):
        raise ValueError("Разрешён только один безопасный запрос SELECT.")

    sql = sql.strip()
    limit = _TRAILING_LIMIT.search(sql)
    if limit:
        return f"{sql[:limit.start()]}\nLIMIT {min(int(limit[1]), ROW_LIMIT)}"
    # Wrap queries that may already have a compound LIMIT, such as LIMIT ... OFFSET.
    if re.search(r"\bLIMIT\b", sql, re.IGNORECASE):
        return f"SELECT * FROM (\n{sql}\n)\nLIMIT {ROW_LIMIT}"
    return f"{sql}\nLIMIT {ROW_LIMIT}"


def _authorize(action, table, column, database, _source):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and database in {"main", None} and table in _ALLOWED_COLUMNS:
        # SQLite reports an empty column name for count(*) without other column reads.
        if not column or column in _ALLOWED_COLUMNS[table]:
            return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and column in _ALLOWED_FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def ask(db_path: Path, question: str) -> dict:
    query, heading = BY_CATEGORY, "Обращения по категориям"
    normalized = " ".join(re.findall(r"\w+", question.casefold()))
    for keywords, candidate, label in _ROUTES:
        if any(keyword in normalized for keyword in keywords):
            query, heading = candidate, label
            break

    sql = validate_sql(query)
    with closing(sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.set_authorizer(_authorize)
        result = db.execute(sql)
        columns = [column[0] for column in result.description]
        rows = [list(row) for row in result]

    summary = f"{heading}. Строк в выдаче: {len(rows)}." if rows else f"{heading}. Совпадений пока нет."
    return {
        "question": question,
        "answer_summary": summary,
        "sql": sql,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "llm_mode": "local_fallback",
    }
