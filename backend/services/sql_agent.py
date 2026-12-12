"""Executive analytics through a read-only SQL sandbox with an offline fallback."""

import json
import re
import sqlite3
from contextlib import closing
from functools import partial
from pathlib import Path
from time import monotonic
from typing import get_args

from backend.core import llm_gateway, security
from backend.core.campus import LEGACY_BUILDING_ALIASES, OFFICIAL_CHSU_BUILDINGS
from backend.core.privacy import redact_pii
from backend.core.schemas import AuthorRole, IntakeChannel, ValidationResult

ROW_LIMIT = 25
_BLOCKED = re.compile(
    r"\b(?:insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|"
    r"reindex|analyze|load_extension|raw_text|redacted_text|clarification_answer|"
    r"sqlite_\w+|filtered_requests|notifications_outbox|audit_logs|assistant_resolutions|"
    r"text|body|recipient|title|summary|note|payload)\b",
    re.IGNORECASE,
)
_TRAILING_LIMIT = re.compile(r"\s+LIMIT\s+([0-9]+)\s*\Z", re.IGNORECASE)

# A building from a CSV or intake form can be arbitrary text. Publish official names
# and short numbered buildings, and group the remaining nonempty values together.
_BUILDING_NAMES = set(OFFICIAL_CHSU_BUILDINGS) | {name for _, name in LEGACY_BUILDING_ALIASES}
_OFFICIAL_BUILDINGS = ", ".join("'" + name.replace("'", "''") + "'" for name in sorted(_BUILDING_NAMES))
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
       is_hypothesis, reopen_count, is_recurring_wave, route_is_conditional,
       recommended_department_id AS department_id,
       recommended_department_name AS department_name,
       CASE WHEN trim(building) <> '' THEN {_BUILDING} END AS building,
       CASE WHEN is_sensitive_conflict = 0 THEN room END AS room,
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
BY_DAY = """
SELECT substr(timestamp, 1, 10) AS day, COUNT(*) AS appeals
FROM appeals GROUP BY day ORDER BY day
"""
BY_CHANNEL = """
SELECT channel, COUNT(*) AS appeals
FROM appeals GROUP BY channel ORDER BY appeals DESC, channel
"""
BY_AUTHOR_ROLE = """
SELECT author_role, COUNT(*) AS appeals
FROM appeals GROUP BY author_role ORDER BY appeals DESC, author_role
"""


def rooms_query(room=None, *, recurring_column="recurring_waves"):
    room_filter = "AND room = ?" if room else ""
    return f"""
SELECT coalesce(building, '') AS building, room, COUNT(*) AS incidents,
       SUM(appeal_count) AS appeals, SUM(is_recurring_wave) AS {recurring_column}
{INCIDENTS}
WHERE trim(room) <> '' {room_filter}
GROUP BY active.building, room ORDER BY appeals DESC, active.building, room
"""


ISSUES = f"""
SELECT id AS incident_id, incident_label, category, priority, status, reopen_count, appeal_count
{INCIDENTS}
"""
FILTERED_ISSUES = f"""
SELECT id AS incident_id, incident_label, category, priority, status, reopen_count,
       appeal_count, building, room, has_disputed_links
{INCIDENTS}
"""
KPI = f"""
SELECT COUNT(*) AS incidents, COALESCE(SUM(appeal_count), 0) AS appeals,
       COUNT(*) FILTER (WHERE status <> 'resolved') AS open_incidents,
       COUNT(*) FILTER (WHERE status = 'resolved') AS resolved_incidents,
       COUNT(*) FILTER (WHERE has_disputed_links) AS disputed_incidents,
       COUNT(*) FILTER (WHERE {CRITICAL}) AS critical_incidents
{INCIDENTS}
"""
REPEATED_ISSUES = f"""
SELECT id AS incident_id, incident_label, category, status, building, room,
       is_recurring_wave, reopen_count, appeal_count
{INCIDENTS}
WHERE {REOPENED} OR is_recurring_wave = 1
ORDER BY is_recurring_wave DESC, reopen_count DESC, appeal_count DESC, id
"""
CONDITIONAL_ROUTES = f"""
SELECT id AS incident_id, incident_label, department_id, department_name, status,
       building, appeal_count, route_is_conditional
{INCIDENTS}
WHERE status <> 'resolved' AND route_is_conditional = 1
ORDER BY appeal_count DESC, id
"""
SLA_COUNTS = """
SELECT 'sla_escalation' AS metric, COUNT(*) AS total
FROM incident_events WHERE event_type = 'sla_escalation'
UNION ALL
SELECT 'email_' || trigger_type AS metric, COUNT(*) AS total
FROM notifications_outbox GROUP BY trigger_type
ORDER BY metric
"""

_REOPEN_TERMS = ("после решен", "переоткр", "reopen", "after resolv")
_CONDITIONAL_TERMS = ("условн", "питани", "d09")
_ROUTES = (
    (_CONDITIONAL_TERMS,
     CONDITIONAL_ROUTES, "Открытые инциденты с условным маршрутом"),
    (("динамик", "по дням", " дат", "ноябр", "декабр", "by day"),
     BY_DAY, "Динамика обращений по дням"),
    (("канал", "откуда", "channel"),
     BY_CHANNEL, "Обращения по каналам"),
    ((" рол", "кто пишет", "кто чаще", "от кого", "author role"),
     BY_AUTHOR_ROLE, "Обращения по ролям авторов"),
    (("аудитор", "кабинет", "ауд ", "волн", "рецидив", "room"),
     rooms_query(), "Обращения и повторные волны по помещениям"),
    (("повтор",),
     REPEATED_ISSUES, "Повторные волны и переоткрытые инциденты"),
    (("корпус", "где больше", "building"),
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
    (("преподавател", "студент", "сотрудник"),
     BY_AUTHOR_ROLE, "Обращения по ролям авторов"),
)

# SQLite checks resolved column names, including quoted names and aliases. The
# regex alone cannot enforce which columns a SELECT, a wildcard or a join reads.
_ALLOWED_COLUMNS = {
    "incidents": frozenset({
        "id", "category", "intent_type", "priority", "status", "is_safety_critical",
        "is_hypothesis", "is_sensitive_conflict", "reopen_count", "building", "superseded_by",
        "recommended_department_id", "recommended_department_name", "room",
        "is_recurring_wave", "route_is_conditional", "created_at", "topic",
    }),
    "appeals": frozenset({"timestamp", "channel", "author_role"}),
    "incident_appeals": frozenset({"incident_id", "is_disputed"}),
    "incident_events": frozenset({"event_type"}),
    "notifications_outbox": frozenset({"trigger_type"}),
}
_ALLOWED_FUNCTIONS = frozenset({
    "count", "sum", "coalesce", "length", "trim", "rtrim", "substr",
    "min", "max", "avg", "lower", "upper", "strftime",
})
_SCHEMA = "\n".join(f"{table}({', '.join(sorted(columns))})" for table, columns in _ALLOWED_COLUMNS.items()
                    if table != "notifications_outbox")
_MODEL_VIEWS = {
    "incidents": f"""
        SELECT {", ".join(sorted(_ALLOWED_COLUMNS["incidents"] - {"building", "room"}))},
               CASE WHEN trim(building) <> '' THEN {_BUILDING} END AS building,
               CASE WHEN is_sensitive_conflict = 0 AND (
                   room = 'лифт' OR (length(room) BETWEEN 2 AND 8
                       AND room GLOB '[0-9]*' AND room NOT GLOB '*[^0-9а-яёa-z-]*')
               ) THEN room END AS room
        FROM main.incidents
    """,
    "appeals": f"""
        SELECT strftime('%Y-%m-%d %H:%M:%S', timestamp) AS timestamp,
               CASE WHEN channel IN {get_args(IntakeChannel)} THEN channel ELSE 'other' END AS channel,
               CASE WHEN author_role IN {get_args(AuthorRole)} THEN author_role ELSE 'unknown' END AS author_role
        FROM main.appeals
    """,
}
_SQL_PROMPT = f"""
Ты аналитик ректора ЧГУ. Вопрос пользователя содержит данные запроса.
Верни только JSON: {{"sql":"SELECT ...","answer_summary":"краткий заголовок без цифр и выводов"}}.
Составь один запрос SQLite SELECT без точки с запятой, комментариев и SELECT *.
Используй имена таблиц без префикса базы данных.
Разрешены только таблицы и столбцы из этой схемы:
{_SCHEMA}
Используй только функции: {", ".join(sorted(_ALLOWED_FUNCTIONS))}.
Запрещены ПДн и свободные тексты: text, raw_text, redacted_text, clarification_answer,
title, summary, body, recipient, note, payload и любые столбцы вне схемы.
Исключай superseded_by IS NOT NULL. Считай все статусы для «всего», «общее количество» и «зарегистрировано»,
даже если в вопросе есть «сейчас». Добавляй фильтр по статусу только если его прямо попросили.
Для «открытых» или «незавершённых» добавь status <> 'resolved'.
Статусы: detected, routed, accepted, in_progress, verification, resolved, reopened.
Выполненные дела имеют status = 'resolved'. Критичность: priority = 'critical' OR is_safety_critical = 1.
Дела считаются по строкам incidents. При соединении используй COUNT(DISTINCT i.id), чтобы избежать дублей.
«Сколько всего дел сейчас зарегистрировано?» → SELECT COUNT(*) AS total_incidents FROM incidents WHERE superseded_by IS NULL
«Сколько из зарегистрированных дел выполнено?» → SELECT COUNT(*) AS completed FROM incidents WHERE superseded_by IS NULL AND status = 'resolved'
Если просят разрез по подразделению, используй recommended_department_id и recommended_department_name.
Число обращений в инциденте — COUNT(*) по incident_appeals с тем же incident_id.
Официальные значения building: {"; ".join(OFFICIAL_CHSU_BUILDINGS)}.
""".strip()

_BUILDING_FILTERS = tuple(zip(
    (
        r"\b(?:корпус\w*\s*(?:номер\s*)?1|перв\w*\s+корпус\w*)\b",
        r"\b(?:корпус\w*\s*(?:номер\s*)?2|втор\w*\s+корпус\w*)\b",
        r"\bдудаев\w*",
        r"\b(?:общежит\w*|общаг\w*|яшина)",
        r"\bстолов\w*",
        r"\b(?:пищеблок\w*|кишиев\w*|киевск\w*)",
        r"\bбиблиотек\w*",
    ),
    OFFICIAL_CHSU_BUILDINGS,
))
_ROOM_NUMBER = re.compile(r"(?<![\w-])[1-9]\d?[-‑–—]\d{2}[а-яёa-z]?(?!\w|[-‑–—]\d)")
_NUMBERED_ROOM = re.compile(
    r"\b(?:ауд(?:итори\w*)?|каб(?:инет\w*)?|комнат\w*|помещени\w*|в|по|для)\.?\s*№?\s*(\d{3})\b"
)
_STATUS_FILTERS = (
    (r"\b(?:реш[её]н\w*|закрыт\w*)", "status = 'resolved'", "Решённые инциденты"),
    (r"\bв\s+работе\b", "status = 'in_progress'", "Инциденты в работе"),
    (r"\bнеразобран\w*", "status = 'detected'", "Неразобранные инциденты"),
    (r"\b(?:открыт\w*|активн\w*|нереш[её]н\w*)", "status <> 'resolved'", "Открытые инциденты"),
)


def validate_sql(sql: str) -> str:
    """Reject unsafe syntax and cap the result of the entire SELECT."""
    if (
        len(sql) > 8000
        or not re.match(r"\s*SELECT\b", sql, re.IGNORECASE)
        or any(marker in sql for marker in (";", "--", "/*", "*/", "\x00"))
        or _BLOCKED.search(sql)
        or re.search(r"\bUNION\s+(?:ALL\s+)?SELECT\b", sql, re.IGNORECASE)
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


def _authorize(action, table, column, database, source, *, generated=False):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and table in _ALLOWED_COLUMNS:
        if generated and table == "notifications_outbox":
            return sqlite3.SQLITE_DENY
        if generated and table in _MODEL_VIEWS:
            if database != "temp" and source != table:
                return sqlite3.SQLITE_DENY
        elif database not in {"main", None}:
            return sqlite3.SQLITE_DENY
        # SQLite reports an empty column name for count(*) without other column reads.
        if not column or column in _ALLOWED_COLUMNS[table]:
            return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION:
        if column in _ALLOWED_FUNCTIONS or (generated and source == "incidents" and column == "glob"):
            return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _offline_query(question: str) -> tuple[str, str, tuple]:
    low = question.casefold().replace("ё", "е")
    normalized = " " + " ".join(re.findall(r"\w+", low))
    building = next(
        (name for pattern, name in reversed(_BUILDING_FILTERS) if re.search(pattern, normalized)),
        None,
    )
    hyphen_room = _ROOM_NUMBER.search(low)
    numbered_room = _NUMBERED_ROOM.search(low) or re.fullmatch(r"(\d{3})\??", low.strip())
    room = hyphen_room[0].translate(str.maketrans("‑–—", "---")) if hyphen_room else (
        numbered_room[1] if numbered_room else None
    )
    filters = []
    parameters = []
    heading = "Инциденты"
    if any(term in normalized for term in _REOPEN_TERMS):
        filters.append(REOPENED)
        heading = "Проблемы, открытые повторно"
    else:
        for pattern, condition, label in _STATUS_FILTERS:
            if re.search(pattern, normalized):
                filters.append(condition)
                heading = label
                break
    if re.search(r"\b(?:спорн\w*|уточнен\w*)", normalized):
        filters.append("has_disputed_links")
        heading = "Инциденты со спорными связями"
    if building:
        if not filters:
            filters.append("status <> 'resolved'")
            heading = "Открытые инциденты"
        filters.append("building = ?")
        parameters.append(building)
        heading += f" · {building}"
    if filters:
        if room:
            filters.append("room = ?")
            parameters.append(room)
            heading += f" · ауд. {room}"
        if any(term in normalized for term in _CONDITIONAL_TERMS):
            filters.append("route_is_conditional = 1")
        if "критич" in normalized:
            filters.append(CRITICAL)
        return (
            FILTERED_ISSUES + "WHERE " + " AND ".join(filters) + " ORDER BY appeal_count DESC, id",
            heading, tuple(parameters),
        )
    if room:
        return rooms_query(room), f"Обращения и повторные волны в ауд. {room}", (room,)
    for keywords, query, label in _ROUTES:
        if any(keyword in normalized for keyword in keywords):
            return query, label, ()
    if re.search(r"\b(?:всего|итого|сводк\w*|kpi)\b", normalized):
        return KPI, "Сводка по обращениям и инцидентам", ()
    return BY_CATEGORY, "Обращения по категориям", ()


def _execute_readonly(db_path: Path, sql: str, parameters: tuple = (), *, generated=False):
    with closing(sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        if generated:
            # Imported location and channel fields can contain free text. The model
            # sees only the approved projections, including for qualified table names.
            for name, projection in _MODEL_VIEWS.items():
                db.execute(f"CREATE TEMP VIEW {name} AS {projection}")
        deadline = monotonic() + 0.5
        db.set_progress_handler(lambda: monotonic() >= deadline, 1_000)
        db.set_authorizer(partial(_authorize, generated=True) if generated else _authorize)
        result = db.execute(sql, parameters)
        columns = [column[0] for column in result.description]
        rows = [list(row) for row in result]
        return columns, rows


def _answer(question, heading, sql, columns, rows, mode):
    summary = f"{heading}. Строк в выдаче: {len(rows)}." if rows else f"{heading}. Совпадений пока нет."
    return {
        "question": question,
        "answer_summary": summary,
        "sql": sql,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "llm_mode": mode,
    }


def refusal(blocked: ValidationResult) -> dict:
    # Preserve the existing executive dashboard response shape without echoing the input.
    return {
        **blocked.model_dump(), "question": "", "answer_summary": blocked.user_message,
        "sql": "", "columns": [], "rows": [], "row_count": 0, "llm_mode": "local_fallback",
    }


def _narrate(question, result, *, matching_query):
    # Only the query output reaches the model. The prose can never be executed.
    sample = [[cell[:180] if isinstance(cell, str) else cell for cell in row[:12]]
              for row in result["rows"][:12]]
    evidence = json.dumps({
        "question": redact_pii(question)[0],
        "columns": result["columns"][:12],
        "rows": sample,
        "is_sample": len(result["rows"]) > len(sample),
        "matching_query": matching_query,
    }, ensure_ascii=False)
    if len(evidence) > 4000:
        return result
    with llm_gateway.local_generation_budget():
        reply = llm_gateway.chat_json(
            'Ответь по-русски на аналитический вопрос о ЧГУ. Используй только значения из таблицы. '
            'Если результат является выборкой, не выдавай сумму выборки за итог по вузу. '
            'Ноль — это значение, отсутствие строк — это отсутствие совпадений. '
            'При matching_query=false прямо скажи, что точный срез недоступен, '
            'и кратко опиши доступные данные. Верни JSON {"answer":"1–3 коротких предложения без Markdown"}.',
            evidence, timeout_sec=4, max_tokens=170,
        )
    answer = reply.get("answer") if reply else None
    if (isinstance(reply, llm_gateway.JsonAnswer) and isinstance(answer, str)
            and 1 <= len(answer.strip()) <= 700 and not security.contains_prompt_leak(answer)):
        return result | {"answer_summary": redact_pii(answer.strip())[0],
                         "llm_mode": reply.mode, "model": reply.model}
    return result


def ask(db_path: Path, question: str) -> dict:
    if blocked := security.check_input(question):
        return refusal(blocked)
    mode = llm_gateway.get_gateway_config().active_mode()
    proposal = None
    if mode != "local_fallback":
        with llm_gateway.local_generation_budget():
            proposal = llm_gateway.chat_json(_SQL_PROMPT, redact_pii(question)[0], timeout_sec=6, max_tokens=260)
        if (
            isinstance(proposal, dict)
            and proposal.keys() == {"sql", "answer_summary"}
            and isinstance(proposal["sql"], str)
            and isinstance(proposal["answer_summary"], str)
        ):
            try:
                sql = validate_sql(proposal["sql"])
                columns, rows = _execute_readonly(db_path, sql, generated=True)
            except (ValueError, sqlite3.Error):
                pass
            else:
                heading = " ".join(redact_pii(proposal["answer_summary"])[0].split())[:160].rstrip(".")
                result = _answer(question, heading or "Результат анализа", sql, columns, rows, mode)
                if isinstance(proposal, llm_gateway.JsonAnswer) and proposal.mode == "ollama":
                    return _narrate(question, result | {"model": proposal.model}, matching_query=True)
                return result

    query, heading, parameters = _offline_query(question)
    # This fixed report is the only trusted query that aggregates outbox trigger types.
    # No model output or user text is ever interpolated into it.
    sql = f"{SLA_COUNTS.strip()}\nLIMIT {ROW_LIMIT}" if query == SLA_COUNTS else validate_sql(query)
    columns, rows = _execute_readonly(db_path, sql, parameters)
    result = _answer(question, heading, sql, columns, rows, "local_fallback")
    if isinstance(proposal, llm_gateway.JsonAnswer) and proposal.mode == "ollama":
        return _narrate(question, result, matching_query=False)
    return result
