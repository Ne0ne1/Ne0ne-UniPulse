"""Transactional persistence for the P0 incident workflow."""

import json
import os
import re
import sqlite3
from collections import defaultdict
from contextlib import contextmanager, closing
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from time import perf_counter, time
from uuid import NAMESPACE_URL, uuid4, uuid5

from pydantic import BaseModel

from backend.core import pipeline, security, workspace_hints as hints
from backend.core.campus import OFFICIAL_CHSU_BUILDINGS
from backend.core.normalizer import normalize_appeal
from backend.core.privacy import detect_sensitive_conflict, redact_pii
from backend.core.schemas import (
    AppealDetail,
    AppealIn,
    AppealLink,
    AssistantAnswer,
    AssistantResolution,
    ClarificationRequest,
    ClarificationResponse,
    DepartmentIn,
    EvidenceGraph,
    ImportCsvResponse,
    IncidentDetail,
    IncidentDraft,
    IncidentEventOut,
    IncidentStatus,
    IncidentSummary,
    IntentType,
    PriorityLevel,
    RagSource,
    StaffActionRequest,
    StaffCaseDetail,
    StaffCaseItem,
    StaffCompleteOut,
    StaffHelpOut,
    StaffNotification,
    StaffProfile,
    StaffRecurrenceInfo,
    ValidationDecision,
    ValidationResult,
)
from backend.db.database import OFFICIAL_DEPARTMENT_IDS, upsert_departments
from backend.services import sql_agent
from backend.services.email_notifier import (
    OutboxEmailOut,
    PRIORITY_LABELS,
    TriggerType,
    build_email,
    deliver_email,
    email_title,
    mailbox,
    resolve_recipient,
)
from backend.services.live_events import LiveEvents, StaffEvent, StaffEventName


class WorkflowError(Exception):
    def __init__(self, status: int, code: str, message: str, **details):
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details


class DisputedAppeal(BaseModel):
    appeal_id: int
    external_id: str
    incident_id: int
    incident_title: str
    timestamp: str
    text: str
    disputed_reason: str | None
    clarification_question: str | None


class AppealIntakeResult(BaseModel):
    assistant_answer: AssistantAnswer | None = None
    validation_decision: ValidationDecision = "valid"
    needs_review: bool = False
    external_id: str
    appeal_id: int
    incident_id: int
    incident_title: str
    category: str
    priority: PriorityLevel
    intent_type: IntentType
    status: IncidentStatus
    is_safety_critical: bool
    rag_sources: list[RagSource]
    previous_incident_id: int | None = None
    is_possible_recurrence: bool = False


class IncidentMatch(BaseModel):
    id: int
    title: str
    appeal_count: int
    status: IncidentStatus
    building: str | None
    room: str | None
    recommended_department_id: str
    recommended_department_name: str


class CampusPulseItem(IncidentMatch):
    category: str
    priority: PriorityLevel
    is_recurring_wave: bool
    recurrence_label: str | None
    updated_at: str
    time_window_label: str = ""


INCIDENT_QUERY = """
SELECT i.*,
       (SELECT COUNT(*) FROM incident_appeals WHERE incident_id = i.id) AS appeal_count,
       EXISTS (SELECT 1 FROM incident_appeals WHERE incident_id = i.id AND is_disputed = 1)
           AS has_disputed_links
FROM incidents i
"""
MEMBERS_QUERY = """
SELECT a.*, l.link_reason, l.similarity_score, l.is_disputed, l.disputed_reason,
       l.clarification_question
FROM incident_appeals l JOIN appeals a ON a.id = l.appeal_id
WHERE l.incident_id = ? ORDER BY a.id
"""
NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
PUBLIC_CASE = "i.is_sensitive_conflict = 0 AND i.executive_owner_role IS NULL"
PUBLIC_INCIDENT = f"i.superseded_by IS NULL AND i.status <> 'resolved' AND {PUBLIC_CASE}"
PUBLIC_ORDER = "i.is_safety_critical DESC, i.is_recurring_wave DESC, appeal_count DESC, i.updated_at DESC, i.id DESC"
PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
NEXT_PRIORITY = {"low": "medium", "medium": "high", "high": "critical", "critical": "critical"}
OUTBOX_QUERY = """
SELECT o.*, i.category, i.is_sensitive_conflict
FROM notifications_outbox o JOIN incidents i ON i.id = o.incident_id
"""
STAFF_QUERY = f"""
SELECT i.*,
    CAST(ROUND((julianday(i.claim_expires_at) - julianday(i.assigned_at)) * 1440) AS INTEGER)
        AS claim_ttl_minutes,
    (SELECT MIN(a.timestamp) FROM incident_appeals l JOIN appeals a ON a.id = l.appeal_id
     WHERE l.incident_id = i.id) AS first_appeal_at,
    (SELECT status FROM notifications_outbox WHERE id = i.resolution_notification_id)
        AS notification_status
FROM ({INCIDENT_QUERY}) i
"""
STAFF_RESOLUTION_FACTS = f"""
    (julianday(r.resolved_at) - julianday(r.created_at)) * 1440 AS resolution_minutes,
    EXISTS (SELECT 1 FROM incidents i WHERE i.previous_incident_id = r.id
        AND i.superseded_by IS NULL AND {PUBLIC_CASE}) AS has_recurrence
"""
STAFF_ORDER = """
ORDER BY i.is_safety_critical DESC,
    CASE i.priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
    appeal_count DESC, i.is_possible_recurrence DESC, i.is_recurring_wave DESC,
    i.created_at ASC, i.id ASC
"""
DIRECTOR_SCOPE = ("D01", "D03", "D04", "D05", "D07")
IMFIT_BUILDING = OFFICIAL_CHSU_BUILDINGS[2]
IMFIT_DIRECTOR = "Директор ИМФиТ"
IMFIT_DIRECTOR_SERVICES = ("D01", "D02", "D03", "D04", "D05", "D07", "D11", "D12")
RECTOR_UNITS = {
    "imfit": "ИМФиТ (б-р Дудаева, 17)",
    "corp2": "Учебный корпус №2 (ул. А. Шерипова, 32)",
    "corp1": "Учебный корпус №1 (ул. А. Шерипова, 32)",
    "dormitory": "Общежитие ЧГУ (ул. Льва Яшина, 31)",
    "campus": "Питание и библиотека",
    "university": "Общеуниверситетские и цифровые сервисы",
}
RECTOR_BUILDINGS = dict(zip(OFFICIAL_CHSU_BUILDINGS[:4], ("corp1", "corp2", "imfit", "dormitory")))
DEMO_EMPLOYEES = {
    "D02": ("Магомед Исаев", "Тимур Алиев"),
    "D04": ("Зарема Умарова", "Мадина Сулейманова"),
    "D06": ("Аминат Бекова", "Халид Саидов"),
    "D09": ("Лейла Ахмадова", "Саид Батаев"),
    "D11": ("Мансур Вахаев", "Хава Магомадова"),
    "D12": ("Ислам Мусаев", "Адам Хасанов", "Руслан Дадаев"),
}
DEMO_RESOLUTIONS = {
    "D02": "Заявка проверена на месте. Неисправность устранена.",
    "D04": "Данные проверены. Заявка обработана, результат доступен заявителю.",
    "D06": "Проблему проверили на месте. Работы завершены.",
    "D07": "Доступ проверен и восстановлен.",
    "D09": "Обращение проверено, замечание устранено.",
    "D11": "Настройки обновлены. Доступ к системе проверен.",
    "D12": "Работа оборудования восстановлена. Подключение проверено.",
}
VICE_RECTOR_UNITS = {
    "digital": ("ИТ и цифровая среда", frozenset({"D01", "D11", "D12"})),
    "engineering": ("Инженерная инфраструктура и ремонт", frozenset({"D02"})),
    "campus": ("Общежития и питание", frozenset({"D06", "D09"})),
    "education": ("Учебный процесс и кадры", frozenset({"D03", "D04", "D05", "D07", "D08", "D10", "D13", "D14"})),
}
DIRECTION_SCOPES = {
    "infrastructure": ("D01", "D02", "D06", "D09", "D11", "D12"),
    "finance": ("D04", "D05", "D13", "D14"),
}
STAFF_DELIVERY = {"sent_smtp": "sent", "outbox_demo": "queued_demo", "failed": "failed"}
STAFF_SESSION_SECONDS = 24 * 60 * 60
# The demo profile directory is the authority for campus boundaries.
INFRASTRUCTURE_VICE_RECTOR = "Проректор по инфраструктуре"
STAFF_DEMO_PRESETS = (
    {"full_name": "Сисадмин ИМФиТ", "email": "it.imfit@chesu.ru", "role": "employee",
     "department_id": "D12", "building_scope": OFFICIAL_CHSU_BUILDINGS[2]},
    {"full_name": "Сисадмин Главного корпуса", "email": "it.main@chesu.ru", "role": "employee",
     "department_id": "D12", "building_scope": OFFICIAL_CHSU_BUILDINGS[0]},
    {"full_name": "Инженер капремонта ИМФиТ", "email": "repair.imfit@chesu.ru", "role": "employee",
     "department_id": "D02", "building_scope": OFFICIAL_CHSU_BUILDINGS[2]},
    {"full_name": "Сотрудник студенческих кадров", "email": "hr.students@chesu.ru", "role": "employee",
     "department_id": "D04"},
    {"full_name": "Комендант общежития", "email": "dorm@chesu.ru", "role": "employee",
     "department_id": "D06", "building_scope": OFFICIAL_CHSU_BUILDINGS[3]},
    {"full_name": IMFIT_DIRECTOR, "email": "director.imfit@chesu.ru", "role": "director", "building_scope": IMFIT_BUILDING},
    {"full_name": INFRASTRUCTURE_VICE_RECTOR, "email": "prorector.infra@chesu.ru", "role": "vice_rector",
     "direction": "infrastructure"},
    {"full_name": "Ректор", "email": "rector@chesu.ru", "role": "rector"},
)
STAFF_CAMPUS_SCOPES = {(p["full_name"].casefold(), p["department_id"]): p["building_scope"]
                       for p in STAFF_DEMO_PRESETS if p["role"] == "employee" and "building_scope" in p}
STAFF_BUILDING_MATCH = "(? IS NULL OR i.building = ?)"
STAFF_RELEASE = """
    status = 'routed', assigned_to_id = NULL, assigned_to_name = NULL,
    assigned_at = NULL, claim_expires_at = NULL
"""
HELPER_SCOPE = """EXISTS (
    SELECT 1 FROM case_help_requests h
    WHERE h.incident_id = i.id AND h.target_department_id = ? AND h.status = 'open'
)"""


def _insert(db, table, values):
    columns = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)
    return db.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(values.values())
    ).lastrowid


def _update_incident(db, incident_id, **values):
    assignments = [f"{column} = ?" for column in values]
    assignments.append(f"updated_at = {NOW}")
    db.execute(
        f"UPDATE incidents SET {', '.join(assignments)} WHERE id = ?",
        (*values.values(), incident_id),
    )


def _event(db, incident_id, event_type, actor_role="system", note="", **payload):
    _insert(db, "incident_events", {
        "incident_id": incident_id,
        "event_type": event_type,
        "actor_role": actor_role,
        "note": note,
        "payload": json.dumps(payload, ensure_ascii=False),
    })


def _require(value, field):
    if value is None or value == "":
        raise WorkflowError(422, "VALIDATION_ERROR", f"Укажите {field}.", field=field)
    return value


def _incident(db, incident_id, *, include_superseded=False):
    row = db.execute(INCIDENT_QUERY + " WHERE i.id = ?", (incident_id,)).fetchone()
    if row is None or (row["superseded_by"] is not None and not include_superseded):
        raise WorkflowError(404, "NOT_FOUND", "Инцидент не найден.", incident_id=incident_id)
    return row


def _recompute_incident_state(db, incident_id, *, has_new_disputed=False):
    row = _incident(db, incident_id)
    values = {"needs_human_review": True} if has_new_disputed else {}
    if not row["locked_by_human"]:
        count = row["appeal_count"]
        intent = row["intent_type"]
        recurring = row["is_recurring_wave"]
        # Match the batch priority thresholds using the stored incident and link count.
        if row["is_safety_critical"]:
            priority = "critical"
        elif row["is_sensitive_conflict"]:
            priority = "high"
        elif intent in {"faq", "suggestion"}:
            priority = "medium" if count >= 8 else "low"
        elif count >= 12 or (recurring and count >= 5):
            priority = "critical"
        elif count >= 4 or recurring:
            priority = "high"
        elif intent == "process_delay" or count >= 2:
            priority = "medium"
        else:
            priority = "low"
        values["priority"] = min(row["priority"], priority, key=PRIORITY_ORDER.get)

        if count >= 2:
            location = ", ".join(filter(None, (row["building"], f"помещение {row['room']}" if row["room"] else None)))
            summary = f"Связанных обращений: {count}."
            if location:
                summary += f" Место: {location}."
            if row["recurrence_label"]:
                summary += f" {row['recurrence_label'].rstrip('.')}."
            if row["is_safety_critical"]:
                summary += " Требуется немедленная проверка."
            values["summary"] = summary
    _update_incident(db, incident_id, **values)


def _members(db, incident_id):
    return db.execute(MEMBERS_QUERY, (incident_id,)).fetchall()


def _department_rows(db):
    return [DepartmentIn.model_validate_json(row["data"])
            for row in db.execute("SELECT data FROM departments ORDER BY rowid")]


def _insert_appeal(db, appeal, normalized, *, inherited=None):
    redacted_text, pii_detected = (normalized.redacted_text, normalized.pii_detected)
    if normalized.raw_text != appeal.text:
        redacted_text, pii_detected = redact_pii(appeal.text)
    values = {
        "dedup_key": normalized.dedup_key,
        "external_id": normalized.external_id,
        "timestamp": appeal.timestamp,
        "text": appeal.text,
        "redacted_text": redacted_text,
        "pii_detected": json.dumps(pii_detected, ensure_ascii=False),
        "building": normalized.building,
        "room": normalized.room,
        "category": normalized.category,
        "intent_type": normalized.intent_type,
        "source": appeal.source,
        "author_role": appeal.author_role,
        "channel": appeal.channel,
        "data_origin": appeal.data_origin,
        "is_anonymous": appeal.is_anonymous,
        "applicant_email": mailbox(appeal.applicant_email) if not appeal.is_anonymous else None,
        "needs_review": appeal.needs_review,
        "is_safety_critical": normalized.is_safety_critical,
        "is_sensitive_conflict": normalized.is_sensitive_conflict,
    }
    if inherited is not None:
        for field in ("building", "room", "category", "intent_type"):
            values[field] = inherited[field]
    return _insert(db, "appeals", values)


def _incident_fields(row):
    return dict(row) | {"related_department_ids": json.loads(row["related_department_ids"])}


def _legacy_summary(row):
    fields = _incident_fields(row)
    if row["is_sensitive_conflict"]:
        fields.update(title="Конфиденциальное обращение", cluster_key="", building=None, room=None)
    return fields


def _public_fields(row):
    # Staff titles can contain excerpts from individual appeals or LLM-generated text.
    if row["is_safety_critical"]:
        topic_title = "Угроза электробезопасности в помещении"
    else:
        topic_title = pipeline.TOPIC_TITLES.get(row["topic"], row["category"])
    return dict(row) | {"title": topic_title}


def _matching_incident(db, appeal, *, preview=False):
    return db.execute(
        INCIDENT_QUERY + f"""
        WHERE {PUBLIC_INCIDENT}
          AND i.intent_type = :intent
          AND i.is_safety_critical = :safety
          AND (i.building IS NULL OR :building IS NULL OR i.building = :building)
          AND (
              (:room IS NOT NULL AND i.room = :room AND i.category = :category AND
               (:preview OR i.topic IN (:topic, 'general')
                OR (:topic = 'ucomplex_web' AND i.topic = 'wifi_net')))
              OR (:room IS NULL AND i.room IS NULL AND i.building = :building
                  AND i.topic = :topic AND :topic <> 'general' AND NOT :safety)
              OR (:room IS NULL AND i.room IS NULL AND :building IS NULL AND i.building IS NULL
                  AND i.topic = :topic AND :topic <> 'general'
                  AND (:intent IN ('incident', 'process_delay') OR NOT :preview)
                  AND NOT :safety)
          )
        ORDER BY COALESCE(i.topic = :topic, 0) DESC, COALESCE(i.room = :room, 0) DESC,
                 (SELECT MAX(a.timestamp) FROM incident_appeals l JOIN appeals a ON a.id = l.appeal_id
                  WHERE l.incident_id = i.id) DESC,
                 {PUBLIC_ORDER}
        LIMIT 1
        """,
        {
            "intent": appeal.intent_type,
            "safety": appeal.is_safety_critical,
            "building": appeal.building,
            "room": appeal.room,
            "category": appeal.category,
            "topic": appeal.topic,
            "preview": preview,
        },
    ).fetchone()


def _detail(db, row, role="staff"):
    if role == "student":
        student_fields = {
            "id": row["id"],
            "cluster_key": "",
            "title": "Обращение",
            "category": "",
            "intent_type": "incident",
            "priority": "low",
            "confidence": 0.0,
            "appeal_count": 0,
            "status": row["status"],
            "summary": "Доступен статус обращения.",
            "grouping_rationale": "",
            "recommended_action": "",
            "recommended_department_id": "",
            "recommended_department_name": "",
            "role_notice": "Студенту доступны статус и краткая сводка по категории обращения.",
        }
        if not _executive_owner(row):
            public = _public_fields(row)
            student_fields.update({
                key: public[key]
                for key in ("title", "category", "priority", "appeal_count")
            })
            for key in ("building", "room", "time_window_label", "recommended_department_name"):
                student_fields[key] = redact_pii(public[key])[0] if public[key] is not None else None
            student_fields["summary"] = f"Обращение относится к категории «{public['category']}»."
        return IncidentDetail.model_validate(student_fields)

    fields = _legacy_summary(row)
    members = _members(db, row["id"])
    appeals = []
    protected_content = bool(row["is_sensitive_conflict"])
    for member in members:
        data = dict(member)
        data["pii_detected"] = json.loads(data["pii_detected"])
        if role == "executive" or row["is_sensitive_conflict"]:
            protected = member["is_anonymous"] or member["is_sensitive_conflict"]
            protected_content |= bool(protected)
            data["text"] = "" if protected or row["is_sensitive_conflict"] else data["redacted_text"]
            data["clarification_answer"] = None
            if protected or row["is_sensitive_conflict"]:
                data.update(redacted_text="", pii_detected=[], building=None, room=None, link_reason=None,
                            disputed_reason=None, clarification_question=None)
                if row["is_sensitive_conflict"]:
                    data.update(external_id="", author_role="unknown")
        appeals.append(AppealDetail.model_validate(data))

    fields["rag_sources"] = json.loads(fields["rag_sources"])
    if role == "executive" and not protected_content:
        # A detached confidential appeal can still be reflected in the original card copy.
        protected_content = db.execute(
            """
            SELECT 1 FROM incident_events e
            JOIN appeals a ON a.id = json_extract(e.payload, '$.appeal_id')
            WHERE e.incident_id = ?
              AND (e.event_type = 'split_appeal' OR json_extract(e.payload, '$.action_applied') = 'split_to_new')
              AND (a.is_anonymous = 1 OR a.is_sensitive_conflict = 1)
            LIMIT 1
            """,
            (row["id"],),
        ).fetchone() is not None
    if protected_content:
        fields.update(
            title=f"Инцидент категории «{row['category']}»",
            summary=f"Связанных обращений: {row['appeal_count']}.",
            grouping_rationale=(
                f"Группа категории «{row['category']}» "
                f"содержит {row['appeal_count']} обращений."
            ),
            recommended_action="",
            rag_sources=[],
            building=None,
            room=None,
        )
    graph = pipeline.build_evidence_graph(
        fields["title"], row["category"], fields["building"], fields["room"],
        " ".join(row["recommended_department_name"].split()), row["priority"] == "critical",
        [appeal.model_dump() for appeal in appeals],
        recurrence_label=row["recurrence_label"],
        co_departments=fields["related_department_ids"],
        is_conditional_route=bool(row["route_is_conditional"]),
    ) if appeals else EvidenceGraph()

    if role == "staff":
        events = [
            IncidentEventOut.model_validate(_legacy_event(event, protected=row["is_sensitive_conflict"]))
            for event in db.execute(
                "SELECT * FROM incident_events WHERE incident_id = ? ORDER BY id", (row["id"],)
            )
        ]
    else:
        events = []
        fields["role_notice"] = "Тексты чувствительных и анонимных обращений скрыты."

    return IncidentDetail.model_validate(fields | {
        "appeals": appeals, "events": events, "graph": graph,
    })


def _legacy_event(event, *, protected):
    payload = json.loads(event["payload"])
    row = dict(event) | {"payload": payload}
    if protected:
        row.update(note="", payload={key: payload[key] for key in ("notification_id", "trigger_type") if key in payload})
    return row


def _draft_fields(draft: IncidentDraft):
    values = draft.model_dump(mode="json", exclude={"links", "graph", "recurrence_of_cluster_key"})
    values["rag_sources"] = json.dumps(values["rag_sources"], ensure_ascii=False)
    values["related_department_ids"] = json.dumps(values["related_department_ids"], ensure_ascii=False)
    return values


def _put_link(db, incident_id, appeal_id, link):
    db.execute(
        """
        INSERT INTO incident_appeals
            (incident_id, appeal_id, link_reason, similarity_score, is_disputed,
             disputed_reason, clarification_question)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(appeal_id) DO UPDATE SET
            incident_id = excluded.incident_id,
            link_reason = excluded.link_reason,
            similarity_score = excluded.similarity_score,
            is_disputed = excluded.is_disputed,
            disputed_reason = excluded.disputed_reason,
            clarification_question = excluded.clarification_question
        """,
        (incident_id, appeal_id, link.link_reason, link.similarity_score,
         link.is_disputed, link.disputed_reason, link.clarification_question),
    )


def _save_draft(db, draft, appeal_ids, incident_id=None):
    fields = _draft_fields(draft)
    if incident_id is None:
        if db.execute("SELECT 1 FROM incidents WHERE cluster_key = ?", (draft.cluster_key,)).fetchone():
            fields["cluster_key"] = f"{draft.cluster_key}_{uuid4().hex}"
        incident_id = _insert(db, "incidents", fields)
    else:
        _update_incident(db, incident_id, **fields)
    for link in draft.links:
        _put_link(db, incident_id, appeal_ids[link.external_id], link)
    return incident_id


def _reopen_fields(row):
    return {"status": "reopened", "reopen_count": row["reopen_count"] + (row["status"] != "reopened")}


def _outbox_email(row) -> OutboxEmailOut:
    return OutboxEmailOut.model_validate(dict(row) | {
        "incident_title": email_title(row["category"], row["is_sensitive_conflict"]),
    })


def _record_email(db, incident, trigger: TriggerType, recipient=None):
    department = db.execute(
        "SELECT data FROM departments WHERE id = ?", (incident["recommended_department_id"],)
    ).fetchone()
    contact = DepartmentIn.model_validate_json(department["data"]).escalation_contact if department else None
    subject, body = build_email(incident, trigger)
    email_id = _insert(db, "notifications_outbox", {
        "incident_id": incident["id"],
        "recipient": resolve_recipient(recipient, contact),
        "subject": subject,
        "body": body,
        "status": "outbox_demo",
        "trigger_type": trigger,
    })
    return _outbox_email(db.execute(OUTBOX_QUERY + " WHERE o.id = ?", (email_id,)).fetchone())


def _staff_forbidden():
    return WorkflowError(403, "FORBIDDEN", "Нет доступа к этому разделу или делу.")


def _apply_demo_leadership_scope(profile: StaffProfile) -> StaffProfile:
    if profile.role == "vice_rector" and profile.direction:
        return profile.model_copy(update={"scope_department_ids": list(DIRECTION_SCOPES[profile.direction])})
    if profile.role == "director" and profile.full_name.casefold() == IMFIT_DIRECTOR.casefold():
        return profile.model_copy(update={
            "building_scope": IMFIT_BUILDING, "scope_department_ids": list(IMFIT_DIRECTOR_SERVICES),
        })
    return profile


def _rector_unit(row):
    building = row["building"] or ""
    if building in RECTOR_BUILDINGS:
        return RECTOR_BUILDINGS[building]
    if building in OFFICIAL_CHSU_BUILDINGS[4:] or row["recommended_department_id"] in {"D07", "D09"}:
        return "campus"
    return "university"


def _resolution_durations(completed):
    return [row["resolution_minutes"] for row in completed
            if row["resolution_minutes"] is not None and row["resolution_minutes"] >= 0]


def _completion_facts(completed):
    durations = _resolution_durations(completed)
    return {
        "completed_count": len(completed),
        "completed_hard_count": sum(row["complexity_level"] == "high" for row in completed),
        "average_resolution_minutes": round(sum(durations) / len(durations), 1) if durations else None,
        "no_recurrence_rate": round(sum(not row["has_recurrence"] for row in completed) * 100 / len(completed), 1)
        if completed else None,
    }


def _team_metrics(rows):
    incoming = sum(row["incoming_in_period"] for row in rows)
    open_count = sum(row["incoming_in_period"] and row["status"] != "resolved" for row in rows)
    completed = [row for row in rows if row["completed_in_period"]]
    facts = _completion_facts(completed)
    del facts["completed_hard_count"]
    by_complexity = dict.fromkeys(("high", "medium", "low", "unrated"), 0)
    for row in completed:
        by_complexity[row["complexity_level"] or "unrated"] += 1
    return {
        "incoming_count": incoming,
        "open_count": open_count,
        "resolution_rate": round((incoming - open_count) * 100 / incoming, 1) if incoming else None,
        "by_complexity": by_complexity,
        **facts,
    }


def _fastest_employee(completed_groups):
    candidates = []
    for rows in completed_groups.values():
        durations = _resolution_durations(rows)
        if len(durations) >= 2:
            candidates.append((sum(durations) / len(durations), rows[0]["resolved_by_name"], len(durations)))
    if not candidates:
        return None
    average, name, count = min(candidates, key=lambda match: (match[0], -match[2], match[1]))
    return {"employee_name": name, "average_resolution_minutes": round(average, 1), "count": count}


def _team_unit(unit_id, name, rows, employees=()):
    problems = defaultdict(int)
    completed_groups = defaultdict(list)
    for row in rows:
        if row["incoming_in_period"] and row["status"] != "resolved":
            problems[row["category"]] += 1
        if row["completed_in_period"] and row["resolved_by_id"] and row["resolved_by_name"]:
            completed_groups[row["resolved_by_id"]].append(row)
    return {
        "id": unit_id, "name": name, **_team_metrics(rows),
        "fastest_employee": _fastest_employee(completed_groups),
        "problems": [{"category": category, "open_count": count}
                     for category, count in sorted(problems.items(), key=lambda entry: (-entry[1], entry[0]))],
        "employees": list(employees),
    }


def _route_help(db, row, note):
    if len(note) > security.MAX_TEXT_LENGTH or security.check_input(note):
        raise WorkflowError(422, "VALIDATION_ERROR", "Опишите, какая помощь нужна, обычным текстом до 2000 символов.")
    appeal = AppealIn(external_id="help", timestamp=row["created_at"], text=note,
                      building=row["building"], room=row["room"])
    normalized = pipeline.normalize_live(appeal)
    if normalized.is_sensitive_conflict:
        raise WorkflowError(422, "VALIDATION_ERROR", "Для конфиденциальной жалобы используйте обращение руководителю.")
    departments = [department for department in _department_rows(db)
                   if department.id in OFFICIAL_DEPARTMENT_IDS
                   and (department.id != "D06" or row["building"] == OFFICIAL_CHSU_BUILDINGS[3])]
    if normalized.topic == "general" and re.search(r"\bконфликт\w*", note.casefold()):
        return _require_department(next((department.id for department in departments if department.id == "D05"), None))
    topic = normalized.topic
    department, related = pipeline.route_topic_to_department(
        topic, normalized.is_safety_critical, False, normalized.clean_core_text, departments,
    )
    if department.id != row["recommended_department_id"]:
        return _require_department(department.id)
    if related:
        return _require_department(related[0])
    raise WorkflowError(422, "VALIDATION_ERROR", "Запрос относится к вашему отделу. Уточните, помощь какой службы нужна.")


def _guard_legacy_case(row, *, mutation=False):
    if row["executive_owner_role"] or (mutation and (row["assigned_to_id"] or row["resolved_by_id"])):
        raise _staff_forbidden()


def _executive_owner(row):
    return row["executive_owner_role"] or ("director" if row["is_sensitive_conflict"] else None)


def _staff_access(db, row, profile) -> bool:
    owner_role = _executive_owner(row)
    if owner_role:
        return profile.can_read_inbox_case(owner_role, row["recommended_department_id"])
    if profile.building_scope is not None and row["building"] != profile.building_scope:
        return False
    if row["recommended_department_id"] in profile.scope_department_ids:
        return True
    return profile.role == "employee" and db.execute(
        f"SELECT {HELPER_SCOPE} FROM incidents i WHERE i.id = ?",
        (profile.department_id, row["id"]),
    ).fetchone()[0]


def _staff_case(db, incident_id, profile):
    row = db.execute(STAFF_QUERY + " WHERE i.id = ? AND i.superseded_by IS NULL", (incident_id,)).fetchone()
    if row is None:
        raise WorkflowError(404, "NOT_FOUND", "Дело не найдено.")
    if not _staff_access(db, row, profile):
        raise _staff_forbidden()
    return row


def _staff_item(row) -> StaffCaseItem:
    private = bool(_executive_owner(row))
    priority_label = PRIORITY_LABELS[row["priority"]]
    return StaffCaseItem(
        **dict(row) | {
            "title": "Конфиденциальное обращение" if private else hints.clean_text(row["title"]),
            "category": hints.clean_text(row["category"]),
            "department_id": row["recommended_department_id"],
            "location_or_service": "Личное обращение" if private else hints.location_or_service(row),
            "priority_label": priority_label,
            "priority_rationale": hints.priority_rationale(row, priority_label),
            "claimed_at": row["assigned_at"],
            "notification_status": STAFF_DELIVERY.get(row["notification_status"]),
            "requires_clarification": bool(row["clarification_note"] and row["status"] != "resolved"),
        },
    )


def _staff_detail(db, row, profile) -> StaffCaseDetail:
    private = bool(_executive_owner(row))
    members = _members(db, row["id"])
    appeals = [
        {"id": a["id"], "external_id": a["external_id"],
         "text": hints.clean_text(a["redacted_text"]) or "",
         "timestamp": a["timestamp"], "is_anonymous": a["is_anonymous"],
         "author_role": None if a["is_anonymous"] else a["author_role"]}
        for a in members if private or not a["is_sensitive_conflict"]
    ]
    help_requests = [
        StaffHelpOut.model_validate(dict(help_row))
        for help_row in db.execute(
            """SELECT h.*, d.name AS target_department_name FROM case_help_requests h
               LEFT JOIN departments d ON d.id = h.target_department_id
               WHERE h.incident_id = ? ORDER BY h.id""", (row["id"],),
        )
        if profile.role != "employee" or profile.department_id in (
            row["recommended_department_id"], help_row["target_department_id"],
        ) or profile.user_id == help_row["requested_by_id"]
    ]
    recurrence = None
    if row["previous_incident_id"] is not None:
        previous = db.execute(
            STAFF_QUERY + " WHERE i.id = ?", (row["previous_incident_id"],),
        ).fetchone()
        if previous is not None and _staff_access(db, previous, profile):
            verification = db.execute(
                "SELECT answer FROM case_post_close_answers WHERE incident_id = ? AND question_id = 'verification'",
                (previous["id"],),
            ).fetchone()
            recurrence = StaffRecurrenceInfo(
                previous_incident_id=previous["id"],
                previous_resolution_summary=previous["resolution_summary"],
                previous_verification_note=(verification["answer"] if verification else
                                            hints.recorded_verification(previous["resolution_summary"])),
                previous_owner_name=previous["resolved_by_name"] or previous["assigned_to_name"],
                elapsed_label=hints.elapsed_label(previous["resolved_at"] or previous["updated_at"], row["created_at"]),
            )
    item = _staff_item(row)
    field = not private and bool(row["building"] or row["room"])
    summary = hints.clean_text(row["summary"])
    if private or any(a["is_anonymous"] for a in members):
        summary = next((a["text"][:300] for a in appeals if a["text"]), None)
    return StaffCaseDetail(
        **item.model_dump(),
        summary=summary or f"Связанных обращений: {len(appeals)}.",
        context_kind="field" if field else "administrative",
        building=hints.clean_text(row["building"]) if field else None,
        room=hints.clean_text(row["room"]) if field else None,
        request_date=hints.request_date(row),
        appeals=appeals,
        help_requests=help_requests,
        recurrence_info=recurrence,
        hints=hints.case_hints(row, private=private),
        is_sensitive_conflict=bool(row["is_sensitive_conflict"]),
        executive_owner_role=_executive_owner(row),
        clarification_note=row["clarification_note"],
        merge_rationale=hints.clean_text(row["grouping_rationale"]) if not private else None,
        is_hypothesis=bool(row["is_hypothesis"]),
    )


def _staff_notification(email: OutboxEmailOut) -> StaffNotification:
    return StaffNotification(id=email.id, status=STAFF_DELIVERY[email.status])


def _applicant_notification(db, row, *, note, resolving):
    contact = db.execute("""
        SELECT a.applicant_email
        FROM incident_appeals l JOIN appeals a ON a.id = l.appeal_id
        WHERE l.incident_id = ? AND a.applicant_email IS NOT NULL AND a.is_anonymous = 0
        ORDER BY a.id LIMIT 1
    """, (row["id"],)).fetchone()
    # With no supplied contact there is an Outbox entry, but no SMTP recipient.
    email_id = _insert(db, "notifications_outbox", {
        "incident_id": row["id"],
        "recipient": contact["applicant_email"] if contact else "",
        "subject": f"[ЧГУ · UniPulse] {'Ответ по обращению' if resolving else 'Уточнение по обращению'} №{row['id']}",
        "body": note,
        "status": "outbox_demo",
        "trigger_type": "resolved" if resolving else "manual",
        "staff_only": 1,
    })
    return _outbox_email(db.execute(OUTBOX_QUERY + " WHERE o.id = ?", (email_id,)).fetchone())


def _staff_actor(profile):
    return "staff" if profile.role == "employee" else "executive"


def _require_department(department_id):
    if department_id not in OFFICIAL_DEPARTMENT_IDS:
        raise WorkflowError(422, "VALIDATION_ERROR", "Выберите официальное подразделение D01–D14.")
    return department_id


def _executive_required(profile):
    if profile.role == "employee":
        raise _staff_forbidden()


def _previous_case(db, draft):
    if draft.is_sensitive_conflict or (draft.topic == "general" and not draft.room and not draft.building):
        return None
    return db.execute(f"""
        SELECT i.id FROM incidents i
        WHERE i.superseded_by IS NULL AND i.status = 'resolved' AND {PUBLIC_CASE}
          AND i.recommended_department_id = ? AND i.topic = ? AND i.category = ?
          AND i.building IS ? AND i.room IS ?
          AND julianday(COALESCE(i.resolved_at, i.updated_at)) >= julianday('now', '-30 days')
        ORDER BY julianday(COALESCE(i.resolved_at, i.updated_at)) DESC, i.id DESC LIMIT 1
    """, (draft.recommended_department_id, draft.topic, draft.category, draft.building, draft.room)).fetchone()


class Repository:
    def __init__(self, db):
        self.db = db
        self.rate_limiter = security.RateLimiter()
        self.live_events = LiveEvents()
        self._migrate_security_log()
        if os.getenv("UNIPULSE_DEMO_HISTORY") == "1":
            with self.db.transaction() as connection:
                empty = connection.execute("SELECT NOT EXISTS(SELECT 1 FROM appeals)").fetchone()[0]
            fixture = self.db.data_dir / "appeals.csv"
            if empty and fixture.is_file():
                self.import_appeals(pipeline.load_appeals_csv(fixture), [])
            elif not empty:
                with self.db.transaction(write=True) as connection:
                    self._name_demo_resolutions(connection)

    def _migrate_security_log(self):
        # SQLite cannot extend a CHECK constraint in place. Serialize the schema
        # check and rebuild with the same transaction so concurrent starts are safe.
        with self.db.transaction(write=True) as db:
            schema = db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='filtered_requests'"
            ).fetchone()[0]
            if "reject_security" in schema:
                return
            db.execute("""
                CREATE TABLE filtered_requests_next (
                    id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    redacted_text TEXT NOT NULL,
                    decision TEXT NOT NULL CHECK(decision IN ('reject_noise','reject_offtopic','reject_security')),
                    reason_code TEXT NOT NULL,
                    channel TEXT NOT NULL
                )
            """)
            db.execute("""
                INSERT INTO filtered_requests_next (id, created_at, redacted_text, decision, reason_code, channel)
                SELECT id, created_at, redacted_text, decision, reason_code, channel FROM filtered_requests
            """)
            db.execute("DROP TABLE filtered_requests")
            db.execute("ALTER TABLE filtered_requests_next RENAME TO filtered_requests")

    def blocked_injections_count(self) -> int:
        with self.db.transaction() as db:
            return db.execute(
                "SELECT COUNT(*) FROM filtered_requests WHERE decision='reject_security' AND reason_code='prompt_injection'"
            ).fetchone()[0]

    def recent_security_events(self):
        with self.db.transaction() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM filtered_requests WHERE decision='reject_security' ORDER BY id DESC LIMIT 10"
            )]

    def staff_departments(self):
        names = {department.id: department.name for department in self.departments()}
        return [{"id": department_id, "name": names.get(department_id, department_id)}
                for department_id in sorted(OFFICIAL_DEPARTMENT_IDS)]

    def staff_login(self, payload):
        email = mailbox(payload.email)
        if payload.email and not email:
            raise WorkflowError(422, "VALIDATION_ERROR", "Укажите корректный email.")
        direction = None
        department = None
        if payload.role == "employee":
            department = _require_department(payload.department_id)
            scope = [department]
        elif payload.role == "director":
            scope = list(DIRECTOR_SCOPE)
        elif payload.role == "vice_rector":
            direction = payload.direction or "infrastructure"
            scope = list(DIRECTION_SCOPES[direction])
        else:
            scope = sorted(OFFICIAL_DEPARTMENT_IDS)

        name = " ".join(payload.full_name.split())
        legacy_vice = direction == "infrastructure" and name.casefold() == "проректор" and not email
        if legacy_vice:
            name = INFRASTRUCTURE_VICE_RECTOR
        preset = next((item for item in STAFF_DEMO_PRESETS
                       if item["full_name"].casefold() == name.casefold() and item["role"] == payload.role
                       and item.get("department_id") == department and item.get("direction") == direction
                       and (not email or item["email"] == email.casefold())), None)
        # Corporate addresses identify existing local profiles and keep their assignments.
        identity_name = "Проректор" if preset and direction == "infrastructure" else name
        identity_email = email.casefold() if email and not preset else None
        if preset:
            email = preset["email"]
        building_scope = STAFF_CAMPUS_SCOPES.get((name.casefold(), department))
        identity = json.dumps([identity_name.casefold(), identity_email, payload.role,
                               department, direction], ensure_ascii=False)
        profile = StaffProfile(user_id=str(uuid5(NAMESPACE_URL, f"unipulse/demo/{identity}")),
                               full_name=name, email=email, role=payload.role, department_id=department,
                               scope_department_ids=scope, direction=direction, building_scope=building_scope)
        profile = _apply_demo_leadership_scope(profile)
        if payload.building_scope is not None and payload.building_scope != profile.building_scope:
            raise WorkflowError(422, "VALIDATION_ERROR", "Корпус определяется выбранным демо-профилем.")
        token = token_urlsafe(32)
        now = int(time())
        with self.db.transaction(write=True) as db:
            db.execute("DELETE FROM staff_sessions WHERE expires_at <= ?", (now,))
            db.execute("INSERT INTO staff_sessions(token_digest, profile, expires_at, building_scope) VALUES (?, ?, ?, ?)",
                       (sha256(token.encode()).hexdigest(), profile.model_dump_json(), now + STAFF_SESSION_SECONDS,
                        profile.building_scope))
        return {"token": token, "profile": profile}

    def staff_profile(self, token: str | None) -> StaffProfile:
        if token and len(token) <= 128:
            with self.db.transaction() as db:
                row = db.execute(
                    "SELECT profile, building_scope FROM staff_sessions WHERE token_digest = ? AND expires_at > ?",
                    (sha256(token.encode()).hexdigest(), int(time())),
                ).fetchone()
            if row:
                profile = StaffProfile.model_validate_json(row["profile"]).model_copy(
                    update={"building_scope": row["building_scope"]})
                return _apply_demo_leadership_scope(profile)
        raise WorkflowError(401, "UNAUTHORIZED", "Войдите в рабочее место сотрудника.")

    def staff_logout(self, token):
        with self.db.transaction(write=True) as db:
            db.execute("DELETE FROM staff_sessions WHERE token_digest = ?", (sha256(token.encode()).hexdigest(),))

    def publish_case_event(self, incident_id: int, name: StaffEventName):
        with self.db.transaction() as db:
            row = db.execute(
                """SELECT recommended_department_id, executive_owner_role, is_sensitive_conflict
                   FROM incidents WHERE id = ? AND superseded_by IS NULL""", (incident_id,),
            ).fetchone()
            if row is None:
                return
            helpers = frozenset(h[0] for h in db.execute(
                """SELECT target_department_id FROM case_help_requests
                   WHERE incident_id = ? AND (status = 'open' OR ? = 'case_completed')""",
                (incident_id, name),
            ))
        self.live_events.publish(StaffEvent(
            name, incident_id, row["recommended_department_id"], helpers, _executive_owner(row),
        ))

    def staff_queue(self, profile, requested_department=None):
        if profile.role != "employee" or requested_department not in (None, profile.department_id):
            raise _staff_forbidden()
        department = profile.department_id
        building = profile.building_scope
        self.expire_staff_claims()
        with self.db.transaction() as db:
            row = db.execute("SELECT id, name FROM departments WHERE id = ?", (department,)).fetchone()
            rows = db.execute(STAFF_QUERY + f"""
                WHERE i.superseded_by IS NULL AND i.status <> 'resolved' AND {PUBLIC_CASE}
                  AND (i.recommended_department_id = ? OR {HELPER_SCOPE}) AND {STAFF_BUILDING_MATCH}
                {STAFF_ORDER}
            """, (department, department, building, building)).fetchall()
            counts = db.execute(f"""
                SELECT COALESCE(SUM(MAX(appeal_count - 1, 0)), 0) AS total_appeals_merged,
                       (SELECT COUNT(*) FROM assistant_resolutions) AS faq_self_resolved,
                       (SELECT COUNT(*) FROM filtered_requests WHERE decision <> 'reject_security') AS noise_filtered
                FROM ({INCIDENT_QUERY}) i
                WHERE i.superseded_by IS NULL AND {PUBLIC_CASE} AND i.recommended_department_id = ?
                  AND {STAFF_BUILDING_MATCH}
            """, (department, building, building)).fetchone()
        return {
            "department": dict(row) if row else {"id": department, "name": department},
            "building_scope": building,
            "available": [_staff_item(r) for r in rows if r["assigned_to_id"] is None],
            "in_progress": [_staff_item(r) for r in rows if r["assigned_to_id"] is not None],
            "ai_summary": dict(counts) | {
                "period_label": "За всё время",
                "text": (f"За всё время в подразделении объединено обращений: {counts['total_appeals_merged']}. "
                         f"По университету закрыто через справку: {counts['faq_self_resolved']}, "
                         f"отфильтровано шума: {counts['noise_filtered']}."),
            },
        }

    def staff_case_detail(self, incident_id, profile):
        self.expire_staff_claims()
        with self.db.transaction() as db:
            return _staff_detail(db, _staff_case(db, incident_id, profile), profile)

    def expire_staff_claims(self):
        with self.db.transaction(write=True) as db:
            rows = db.execute(f"""
                UPDATE incidents SET {STAFF_RELEASE}, updated_at = {NOW}
                WHERE status IN ('in_progress', 'verification') AND assigned_to_id IS NOT NULL
                  AND superseded_by IS NULL AND julianday(claim_expires_at) <= julianday('now')
                RETURNING id
            """).fetchall()
            for row in rows:
                _event(db, row["id"], "claim_expired")
        for row in rows:
            self.publish_case_event(row["id"], "queue_updated")

    def staff_event_matches_building(self, incident_id, building):
        with self.db.transaction() as db:
            return db.execute("SELECT 1 FROM incidents WHERE id = ? AND building = ?",
                              (incident_id, building)).fetchone() is not None

    def staff_claim(self, incident_id, profile):
        self.expire_staff_claims()
        with self.db.transaction(write=True) as db:
            row = _staff_case(db, incident_id, profile)
            executive_owner = _executive_owner(row)
            if profile.role != "employee" and not executive_owner:
                raise _staff_forbidden()
            changed = db.execute(f"""
                UPDATE incidents
                SET assigned_to_id = ?, assigned_to_name = ?, assigned_at = {NOW},
                    claim_expires_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now',
                        CASE WHEN is_safety_critical = 1 OR priority = 'critical' THEN '+60 minutes'
                             WHEN recommended_department_id IN ('D02', 'D06', 'D09') THEN '+240 minutes'
                             ELSE '+120 minutes' END),
                    status = 'in_progress', updated_at = {NOW}, executive_owner_role = ?
                WHERE id = ? AND assigned_to_id IS NULL AND status <> 'resolved' AND superseded_by IS NULL
            """, (profile.user_id, profile.full_name, executive_owner, incident_id)).rowcount
            if changed:
                _event(db, incident_id, "case_claimed", _staff_actor(profile), assigned_to_id=profile.user_id)
                row = _staff_case(db, incident_id, profile)
            elif row["assigned_to_id"] != profile.user_id:
                name = row["assigned_to_name"]
                if name:
                    raise WorkflowError(409, "CASE_ALREADY_CLAIMED", f"Дело уже взял(а) {name}", assigned_to_name=name)
                raise WorkflowError(409, "CONFLICT", "Дело уже закрыто.")
            detail = _staff_detail(db, row, profile)
        if changed:
            self.publish_case_event(incident_id, "case_claimed")
        return detail

    def release_case(self, incident_id, profile):
        self.expire_staff_claims()
        with self.db.transaction(write=True) as db:
            row = _staff_case(db, incident_id, profile)
            if row["assigned_to_id"] != profile.user_id:
                raise _staff_forbidden()
            if row["status"] == "resolved":
                raise WorkflowError(409, "CONFLICT", "Дело уже закрыто.")
            db.execute(f"UPDATE incidents SET {STAFF_RELEASE}, updated_at = {NOW} WHERE id = ?", (incident_id,))
            _event(db, incident_id, "case_released", _staff_actor(profile))
            detail = _staff_detail(db, _staff_case(db, incident_id, profile), profile)
        self.publish_case_event(incident_id, "queue_updated")
        return detail

    def verify_draft_access(self, incident_id, profile):
        self.expire_staff_claims()
        with self.db.transaction() as db:
            row = _staff_case(db, incident_id, profile)
            if row["assigned_to_id"] != profile.user_id:
                raise _staff_forbidden()
            if row["status"] == "resolved":
                raise WorkflowError(409, "CONFLICT", "Дело уже закрыто.")

    def staff_help(self, incident_id, profile, payload):
        self.expire_staff_claims()
        with self.db.transaction(write=True) as db:
            row = _staff_case(db, incident_id, profile)
            if _executive_owner(row) or row["assigned_to_id"] != profile.user_id:
                raise _staff_forbidden()
            if row["status"] == "resolved":
                raise WorkflowError(409, "CONFLICT", "Дело уже закрыто.")
            target = (_require_department(payload.target_department_id) if payload.target_department_id is not None
                      else _route_help(db, row, payload.note))
            clean_note = hints.clean_text(payload.note)
            case_building = row["building"]
            case_room = row["room"]
            help_id = _insert(db, "case_help_requests", {
                "incident_id": incident_id, "requested_by_id": profile.user_id,
                "requested_by_name": profile.full_name, "target_department_id": target,
                "note": clean_note,
            })
            _event(db, incident_id, "help_requested", _staff_actor(profile),
                   help_request_id=help_id, target_department_id=target)
            help_row = db.execute("""
                SELECT h.*, d.name AS target_department_name FROM case_help_requests h
                LEFT JOIN departments d ON d.id = h.target_department_id WHERE h.id = ?
            """, (help_id,)).fetchone()
        self.publish_case_event(incident_id, "help_requested")
        # If a colleague discovers a safety-critical hazard (e.g. sparking socket) on site,
        # auto-escalate it into an independent CRITICAL incident + urgent SMTP notification.
        safety_probe = AppealIn(
            external_id=f"#ST-{uuid4().hex.upper()}",
            timestamp=datetime.now().isoformat(timespec="seconds"),
            text=clean_note,
            building=case_building,
            room=case_room,
            author_role="staff",
            channel="staff_intake",
            source="staff_help_escalation",
        )
        if pipeline.normalize_live(safety_probe).is_safety_critical:
            escalated = self.intake_appeal(safety_probe, use_llm=False)
            self.publish_case_event(escalated.incident_id, "queue_updated")
        return StaffHelpOut.model_validate(dict(help_row))

    def staff_complete(self, incident_id, profile, payload) -> StaffCompleteOut:
        self.expire_staff_claims()
        with self.db.transaction(write=True) as db:
            row = _staff_case(db, incident_id, profile)
            private = bool(_executive_owner(row))
            if not private and row["assigned_to_id"] != profile.user_id:
                raise _staff_forbidden()
            # A case can only have one completion. Its resolved state is the
            # durable idempotency record, independent of the client's retry key.
            already_completed = row["status"] == "resolved"
            if already_completed:
                questions = json.loads(row["post_close_questions"])
                email = (db.execute(OUTBOX_QUERY + " WHERE o.id = ?", (row["resolution_notification_id"],)).fetchone()
                         if row["resolution_notification_id"] else None)
                notification = _staff_notification(_outbox_email(email)) if email else None
            else:
                summary = hints.clean_text(payload.resolution_summary)
                questions = hints.post_close_questions(row, summary, private=private)
                email = _applicant_notification(db, row, note=summary, resolving=True)
                _update_incident(
                    db, incident_id, status="resolved", resolution_summary=summary, claim_expires_at=None,
                    complexity_level=payload.complexity_level, resolved_at=db.execute(f"SELECT {NOW}").fetchone()[0],
                    resolved_by_id=profile.user_id, resolved_by_name=profile.full_name,
                    resolution_notification_id=email.id,
                    post_close_questions=json.dumps([q.model_dump() for q in questions], ensure_ascii=False),
                    executive_owner_role=_executive_owner(row),
                )
                db.execute("UPDATE case_help_requests SET status = 'closed' WHERE incident_id = ?", (incident_id,))
                _event(db, incident_id, "case_completed", _staff_actor(profile), notification_id=email.id)
                row = _staff_case(db, incident_id, profile)
            detail = _staff_detail(db, row, profile)
        if not already_completed:
            notification = _staff_notification(self._deliver(email))
            detail.notification_status = notification.status
            self.publish_case_event(incident_id, "case_completed")
        return StaffCompleteOut(case=detail, already_completed=already_completed,
                                notification=notification, post_close_questions=questions)

    def staff_post_close(self, incident_id, profile, payload):
        with self.db.transaction(write=True) as db:
            row = _staff_case(db, incident_id, profile)
            if row["status"] != "resolved":
                raise WorkflowError(409, "CONFLICT", "Дело ещё не закрыто.")
            if row["resolved_by_id"] != profile.user_id:
                raise _staff_forbidden()
            questions = {q["id"]: q["question"] for q in json.loads(row["post_close_questions"])}
            for answer in payload.answers:
                question = questions.get(answer.question_id)
                if question is None:
                    raise WorkflowError(422, "VALIDATION_ERROR", "Вопрос не относится к итогам этого дела.")
                db.execute("""
                    INSERT INTO case_post_close_answers(incident_id, question_id, question, answer)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(incident_id, question_id) DO UPDATE SET answer = excluded.answer
                """, (incident_id, answer.question_id, question, hints.clean_text(answer.answer)))
        return {"saved_count": len({answer.question_id for answer in payload.answers})}

    def staff_request_clarification(self, incident_id, profile, payload):
        self.expire_staff_claims()
        with self.db.transaction(write=True) as db:
            row = _staff_case(db, incident_id, profile)
            if row["assigned_to_id"] != profile.user_id:
                raise _staff_forbidden()
            if row["status"] == "resolved":
                raise WorkflowError(409, "CONFLICT", "Дело уже закрыто.")
            note = hints.clean_text(payload.note)
            email = _applicant_notification(db, row, note=note, resolving=False)
            _update_incident(db, incident_id, status="verification", clarification_note=note,
                             executive_owner_role=_executive_owner(row))
            _event(db, incident_id, "clarification_requested", _staff_actor(profile), notification_id=email.id)
            detail = _staff_detail(db, _staff_case(db, incident_id, profile), profile)
        notification = _staff_notification(self._deliver(email))
        self.publish_case_event(incident_id, "queue_updated")
        return {"case": detail, "notification": notification}

    def staff_my_cases(self, profile):
        self.expire_staff_claims()
        with self.db.transaction() as db:
            rows = db.execute(f"""
                SELECT r.*, {STAFF_RESOLUTION_FACTS}
                FROM ({STAFF_QUERY}) r
                WHERE r.superseded_by IS NULL AND
                ((r.assigned_to_id = ? AND r.status <> 'resolved') OR
                 (r.resolved_by_id = ? AND r.status = 'resolved'))
                ORDER BY COALESCE(r.resolved_at, r.assigned_at) DESC, r.id DESC
            """, (profile.user_id, profile.user_id)).fetchall()
            visible_rows = [row for row in rows if _staff_access(db, row, profile)]
            items = [_staff_item(row) for row in visible_rows]
            requests = db.execute("""
                SELECT h.*, d.name AS target_department_name
                FROM case_help_requests h JOIN incidents i ON i.id = h.incident_id
                LEFT JOIN departments d ON d.id = h.target_department_id
                WHERE i.superseded_by IS NULL AND i.is_sensitive_conflict = 0 AND i.executive_owner_role IS NULL
                  AND (h.requested_by_id = ? OR h.target_department_id = ?)
                  AND (? IS NULL OR i.building = ?)
                ORDER BY h.id DESC
            """, (profile.user_id, profile.department_id, profile.building_scope, profile.building_scope)).fetchall()
            recurrence = db.execute(STAFF_QUERY + f"""
                WHERE i.superseded_by IS NULL AND i.status <> 'resolved' AND {PUBLIC_CASE}
                  AND i.is_possible_recurrence = 1 AND i.previous_incident_id IN (
                      SELECT id FROM incidents WHERE resolved_by_id = ?
                  )
                ORDER BY i.created_at DESC, i.id DESC
            """, (profile.user_id,)).fetchall()
            return {
                "active": [item for item in items if item.status != "resolved"],
                "completed": [item for item in items if item.status == "resolved"],
                "personal_stats": _completion_facts([row for row in visible_rows if row["status"] == "resolved"]),
                "help_requests": [StaffHelpOut.model_validate(dict(r)) for r in requests],
                "recurrence_notices": [
                    {"incident_id": row["id"], "previous_incident_id": row["previous_incident_id"],
                     "text": "Похожий симптом снова зафиксирован. Дело в общей очереди на повторную диагностику."}
                    for row in recurrence if _staff_access(db, row, profile)
                ],
            }

    def staff_executive_inbox(self, profile):
        _executive_required(profile)
        self.expire_staff_claims()
        with self.db.transaction() as db:
            rows = db.execute(STAFF_QUERY + f"""
                WHERE i.superseded_by IS NULL AND NOT ({PUBLIC_CASE})
                {STAFF_ORDER}
            """)
            return [_staff_item(row) for row in rows if _staff_access(db, row, profile)]

    def _staff_team_rows(self, profile, period):
        _executive_required(profile)
        scope = ", ".join("?" for _ in profile.scope_department_ids)
        cutoff = {"all": None, "7d": "-7 days", "30d": "-30 days"}[period]
        with self.db.transaction() as db:
            return db.execute(f"""
                SELECT r.*,
                       (? IS NULL OR julianday(r.created_at) >= julianday('now', ?)) AS incoming_in_period,
                       (r.status = 'resolved' AND (? IS NULL OR
                        julianday(COALESCE(r.resolved_at, r.updated_at)) >= julianday('now', ?))) AS completed_in_period,
                       {STAFF_RESOLUTION_FACTS}
                FROM ({STAFF_QUERY}) r
                WHERE r.superseded_by IS NULL AND r.is_sensitive_conflict = 0 AND r.executive_owner_role IS NULL
                  AND r.recommended_department_id IN ({scope}) AND (? IS NULL OR r.building = ?)
                ORDER BY r.created_at DESC, r.id DESC
            """, (cutoff, cutoff, cutoff, cutoff, *profile.scope_department_ids,
                  profile.building_scope, profile.building_scope)).fetchall()

    def _staff_team_units(self, profile, rows, contributions):
        groups = defaultdict(list)
        if profile.role == "rector":
            for row in rows:
                groups[_rector_unit(row)].append(row)
            return "institutes", [_team_unit(key, name, groups[key]) for key, name in RECTOR_UNITS.items()]
        for row in rows:
            groups[row["recommended_department_id"]].append(row)
        names = {department["id"]: department["name"] for department in self.staff_departments()}
        level = "directions" if profile.role == "vice_rector" else "departments"
        return level, [
            _team_unit(key, names.get(key, key), groups[key],
                       (employee for employee in contributions if employee["department_id"] == key))
            for key in profile.scope_department_ids
        ]

    @staticmethod
    def _staff_team_filter(row, case_filter):
        if case_filter is None:
            return row["incoming_in_period"] or row["completed_in_period"]
        if case_filter == "incoming":
            return row["incoming_in_period"]
        if case_filter == "open":
            return row["status"] != "resolved" and row["incoming_in_period"]
        return row["completed_in_period"] and (
            case_filter == "completed" or (row["complexity_level"] or "unrated") == case_filter
        )

    def staff_executive_cases(self, profile, period, ids, case_filter, unit_id=None, category=None):
        def matches_unit(row):
            if unit_id is None:
                return True
            if profile.role == "rector":
                return _rector_unit(row) == unit_id
            if profile.role == "vice_rector" and unit_id in VICE_RECTOR_UNITS:
                direction = VICE_RECTOR_UNITS.get(unit_id)
                return row["recommended_department_id"] in direction[1]
            return row["recommended_department_id"] == unit_id

        return [_staff_item(r) for r in self._staff_team_rows(profile, period)
                if (not ids or r["id"] in ids) and self._staff_team_filter(r, case_filter)
                and (category is None or r["category"] == category) and matches_unit(r)]

    def staff_executive_team(self, profile, period):
        rows = self._staff_team_rows(profile, period)
        by_employee = defaultdict(list)
        for row in rows:
            if row["completed_in_period"]:
                if row["resolved_by_id"] and row["resolved_by_name"]:
                    by_employee[(row["resolved_by_id"], row["recommended_department_id"])].append(row)
            elif row["status"] != "resolved" and row["incoming_in_period"] and row["assigned_to_id"]:
                by_employee[(row["assigned_to_id"], row["recommended_department_id"])].append(row)

        contributions = []
        completed_by_employee = defaultdict(list)
        for (employee_id, dept), employee_rows in by_employee.items():
            completed = [row for row in employee_rows if row["completed_in_period"]]
            active = [row for row in employee_rows if row["status"] != "resolved"]
            name = completed[0]["resolved_by_name"] if completed else active[0]["assigned_to_name"]
            for row in completed:
                completed_by_employee[row["resolved_by_id"]].append(row)
            contributions.append({
                "employee_id": employee_id, "name": name, "department_id": dept, **_completion_facts(completed),
                "critical_completed_count": sum(bool(row["is_safety_critical"] or row["priority"] == "critical")
                                                for row in completed),
                "active_count": len(active), "case_ids": [row["id"] for row in employee_rows],
            })

        def highlight(*, hard=False):
            candidates = []
            for finished in completed_by_employee.values():
                case_ids = [r["id"] for r in finished if not hard or r["complexity_level"] == "high"]
                if case_ids:
                    candidates.append({"employee_name": finished[0]["resolved_by_name"], "count": len(case_ids),
                                       "case_ids": sorted(case_ids)})
            return min(candidates, key=lambda x: (-x["count"], x["employee_name"], x["case_ids"]), default=None)

        hierarchy_level, units = self._staff_team_units(profile, rows, contributions)
        return {
            "hierarchy_level": hierarchy_level,
            "units": units,
            "period": period,
            **_team_metrics(rows),
            "by_employee": sorted(contributions, key=lambda x: (x["name"], x["department_id"], x["case_ids"])),
            "most_completed": highlight(),
            "most_completed_hard": highlight(hard=True),
            "fastest_employee": _fastest_employee(completed_by_employee),
        }

    def departments(self):
        with self.db.transaction() as db:
            return _department_rows(db)

    @contextmanager
    def analytics_snapshot(self):
        # The legacy SQL agent retains its read-only contract. Its input database
        # contains just the approved analytics columns and excludes private inbox rows.
        with TemporaryDirectory(prefix="unipulse-analytics-") as directory:
            path = Path(directory) / "analytics.sqlite"
            private = "SELECT id FROM incidents WHERE executive_owner_role IS NOT NULL"
            filters = {
                "incidents": "executive_owner_role IS NULL",
                "appeals": f"id NOT IN (SELECT appeal_id FROM incident_appeals WHERE incident_id IN ({private}))",
                "incident_appeals": f"incident_id NOT IN ({private})",
                "incident_events": f"incident_id NOT IN ({private})",
                "notifications_outbox": f"staff_only = 0 AND incident_id NOT IN ({private})",
            }
            with self.db.transaction() as source, closing(sqlite3.connect(path)) as target:
                for table, columns in sql_agent._ALLOWED_COLUMNS.items():
                    names = ", ".join(sorted(columns))
                    values = ", ".join("?" for _ in columns)
                    rows = source.execute(f"SELECT {names} FROM {table} WHERE {filters[table]}")
                    target.execute(f"CREATE TABLE {table} ({names})")
                    target.executemany(f"INSERT INTO {table} VALUES ({values})", rows)
                target.commit()
            yield path

    def executive_analytics(self):
        with self.analytics_snapshot() as path, closing(sqlite3.connect(path)) as db:
            db.row_factory = sqlite3.Row
            totals = db.execute(f"""
                SELECT (SELECT COUNT(*) FROM appeals) AS total_appeals,
                       COUNT(*) AS total_incidents,
                       COUNT(*) FILTER (WHERE status = 'resolved') AS completed_incidents,
                       COUNT(*) FILTER (WHERE {sql_agent.CRITICAL}) AS critical_incidents,
                       COUNT(*) FILTER (WHERE appeal_count > 1) AS grouped_incidents,
                       COUNT(*) FILTER (WHERE is_safety_critical = 1) AS safety_critical_incidents,
                       COUNT(*) FILTER (WHERE has_disputed_links) AS disputed_incidents,
                       COUNT(*) FILTER (WHERE {sql_agent.REOPENED}) AS reopened_incidents,
                       COUNT(*) FILTER (WHERE status <> 'resolved' AND is_recurring_wave = 1)
                           AS recurring_waves,
                       COUNT(*) FILTER (WHERE status <> 'resolved' AND route_is_conditional = 1)
                           AS conditional_routes,
                       COUNT(*) FILTER (WHERE is_hypothesis = 0) AS confirmed_incidents,
                       (SELECT COUNT(*) FROM notifications_outbox) AS outbox_emails,
                       (SELECT COUNT(*) FROM incident_events WHERE event_type = 'sla_escalation')
                           AS sla_escalations
                {sql_agent.INCIDENTS}
            """).fetchone()
            recurring = f"""
                SELECT id AS incident_id, incident_label AS title, category, priority, status,
                       reopen_count, appeal_count
                {sql_agent.INCIDENTS}
                WHERE {sql_agent.REOPENED} OR appeal_count >= 3 OR is_recurring_wave = 1
                ORDER BY reopen_count DESC, is_recurring_wave DESC, appeal_count DESC, id LIMIT 8
            """
            queries = {
                "by_category": sql_agent.BY_CATEGORY,
                "by_department": sql_agent.BY_DEPARTMENT,
                "by_building": sql_agent.BY_BUILDING,
                "by_intent": sql_agent.BY_INTENT,
                "recurring": recurring,
                "by_day": sql_agent.BY_DAY,
                "by_channel": sql_agent.BY_CHANNEL,
                "by_author_role": sql_agent.BY_AUTHOR_ROLE,
                "top_rooms": sql_agent.rooms_query(recurring_column="recurring") + " LIMIT 8",
            }
            return {"totals": dict(totals) | {"ai_resolutions": self.self_resolved_faq_count()}} | {
                name: [dict(row) for row in db.execute(query)]
                for name, query in queries.items()
            }

    def record_resolution(self, resolution: AssistantResolution) -> int:
        with self.db.transaction(write=True) as db:
            db.execute("INSERT INTO assistant_resolutions(topic, doc_id) VALUES (?, ?)", (
                redact_pii(resolution.topic or "")[0][:160], redact_pii(resolution.doc_id or "")[0][:64],
            ))
            return db.execute("SELECT COUNT(*) FROM assistant_resolutions").fetchone()[0]

    def self_resolved_faq_count(self) -> int:
        with self.db.transaction() as db:
            return db.execute("SELECT COUNT(*) FROM assistant_resolutions").fetchone()[0]

    def log_filtered(self, appeal: AppealIn, validation: ValidationResult):
        with self.db.transaction(write=True) as db:
            db.execute("""
                INSERT INTO filtered_requests(redacted_text, decision, reason_code, channel)
                VALUES (?, ?, ?, ?)
            """, (redact_pii(appeal.text)[0][:500], validation.validation_decision,
                  validation.reason_code, redact_pii(appeal.channel)[0][:64]))

    def filtered_noise_count(self) -> int:
        with self.db.transaction() as db:
            return db.execute("SELECT COUNT(*) FROM filtered_requests WHERE decision != 'reject_security'").fetchone()[0]

    def filtered_noise(self, limit: int):
        with self.db.transaction() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM filtered_requests WHERE decision != 'reject_security' ORDER BY id DESC LIMIT ?", (limit,)
            )]

    def reset_incidents(self):
        departments = self.db.seed_departments()
        with self.db.transaction(write=True) as db:
            db.execute("DELETE FROM notifications_outbox")
            db.execute("DELETE FROM incident_events")
            db.execute("DELETE FROM incident_appeals")
            db.execute("UPDATE incidents SET superseded_by = NULL, previous_incident_id = NULL")
            db.execute("DELETE FROM incidents")
            db.execute("DELETE FROM appeals")
            db.execute("DELETE FROM filtered_requests")
            db.execute("DELETE FROM assistant_resolutions")
            if departments:
                db.execute("DELETE FROM departments")
                upsert_departments(db, departments)

    def preview_appeal(self, appeal: AppealIn, *, use_llm: bool = True):
        with self.db.transaction() as db:
            preview = pipeline.preview_appeal(appeal, _department_rows(db), use_llm=use_llm)
            row = None
            if preview.validation_decision == "valid" and not detect_sensitive_conflict(appeal.text, appeal.is_anonymous):
                row = _matching_incident(db, preview, preview=True)
            match = IncidentMatch.model_validate(_public_fields(row)) if row is not None else None
            return preview, match

    def campus_pulse(self) -> list[CampusPulseItem]:
        with self.db.transaction() as db:
            rows = db.execute(f"""
                WITH candidates AS (
                    {INCIDENT_QUERY}
                    WHERE {PUBLIC_INCIDENT} AND appeal_count >= 3
                ), ranked AS (
                    SELECT i.*, ROW_NUMBER() OVER (
                        PARTITION BY i.topic, COALESCE(i.building, ''), COALESCE(i.room, '')
                        ORDER BY i.is_recurring_wave DESC, (
                            SELECT MAX(julianday(a.timestamp))
                            FROM incident_appeals l JOIN appeals a ON a.id = l.appeal_id
                            WHERE l.incident_id = i.id
                        ) DESC, i.appeal_count DESC, i.updated_at DESC, i.id DESC
                    ) AS wave_rank
                    FROM candidates i
                )
                SELECT i.* FROM ranked i WHERE i.wave_rank = 1
                ORDER BY {PUBLIC_ORDER} LIMIT 8
            """)
            return [CampusPulseItem.model_validate(_public_fields(row)) for row in rows]

    def join_incident(self, incident_id: int, appeal: AppealIn) -> AppealIntakeResult:
        with self.db.transaction(write=True) as db:
            incident = _incident(db, incident_id)
            if incident["status"] == "resolved" or _executive_owner(incident):
                raise WorkflowError(409, "CONFLICT", "Инцидент закрыт для подтверждений.",
                                    incident_id=incident_id)
            normalized = normalize_appeal(appeal)
            if normalized.is_sensitive_conflict:
                raise WorkflowError(422, "VALIDATION_ERROR", "Подайте конфиденциальное обращение отдельно.")
            appeal_id = _insert_appeal(db, appeal, normalized, inherited=incident)
            _put_link(db, incident_id, appeal_id, AppealLink(
                external_id=appeal.external_id, link_reason="Подтверждение актуальности (+1)",
                similarity_score=1, is_disputed=False,
            ))
            _recompute_incident_state(db, incident_id)
            actor_role = {"staff": "staff", "executive": "executive"}.get(appeal.author_role, "student")
            _event(db, incident_id, "appeal_joined", actor_role,
                   appeal_id=appeal_id, external_id=appeal.external_id, author_role=appeal.author_role)
            return self._appeal_assignment(db, appeal.external_id)

    def intake_appeal(self, appeal: AppealIn, *, use_llm=True, routing_context: str = "") -> AppealIntakeResult:
        # Keep the original question untouched in both staff and redacted views.
        analysis = appeal.model_copy(update={"text": f"{routing_context}\n{appeal.text}"}) if routing_context else appeal
        normalized = pipeline.normalize_live(analysis)
        with self.db.transaction(write=True) as db:
            match = None if normalized.is_sensitive_conflict else _matching_incident(db, normalized)
            if match is not None:
                return self._attach_intake(db, appeal, normalized, match)
            departments = _department_rows(db)

        # A provider call must not hold SQLite's write lock. Recheck the match when saving.
        batch = pipeline.analyze_batch([analysis], departments, use_llm=use_llm and normalized.topic == "general")
        draft, = batch.incidents
        classified, = batch.normalized_appeals
        with self.db.transaction(write=True) as db:
            match = None if classified.is_sensitive_conflict else _matching_incident(db, classified)
            if match is not None:
                return self._attach_intake(db, appeal, classified, match)
            if not db.execute("SELECT 1 FROM departments WHERE id = ?", (draft.recommended_department_id,)).fetchone():
                # The reference directory may have changed during classification.
                batch = pipeline.analyze_batch([analysis], _department_rows(db), use_llm=False)
                draft, = batch.incidents
                classified, = batch.normalized_appeals
            appeal_id = _insert_appeal(db, appeal, classified)
            incident_id = _save_draft(db, draft, {classified.external_id: appeal_id})
            _event(db, incident_id, "import", external_ids=[classified.external_id])
            previous = _previous_case(db, draft)
            if previous:
                _update_incident(db, incident_id, previous_incident_id=previous["id"], is_possible_recurrence=True)
                _event(db, incident_id, "recurrence_detected", previous_incident_id=previous["id"])
            if draft.is_sensitive_conflict:
                _update_incident(db, incident_id, executive_owner_role="director")
            result = self._appeal_assignment(db, classified.external_id)
            urgent_email = None
            saved = _incident(db, incident_id)
            if not _executive_owner(saved) and (saved["priority"] in {"critical", "high"} or saved["is_safety_critical"]):
                urgent_email = _record_email(db, saved, "urgent_auto")
                _event(db, incident_id, "notify_email", "system", "Автоматическое срочное уведомление ИИ.",
                       notification_id=urgent_email.id, trigger_type="urgent_auto")
        if urgent_email is not None:
            self._deliver(urgent_email)
        if previous:
            self.publish_case_event(incident_id, "recurrence_detected")
        return result

    def _attach_intake(self, db, appeal, normalized, match) -> AppealIntakeResult:
        appeal_id = _insert_appeal(db, appeal, normalized)
        incident_id = match["id"]
        disputed = normalized.topic == "ucomplex_web" and match["topic"] == "wifi_net"
        _put_link(db, incident_id, appeal_id, AppealLink(
            external_id=normalized.external_id,
            link_reason="Совпадает тема или категория и место открытого инцидента",
            similarity_score=1 if match["room"] and match["room"] == normalized.room else 0.75,
            is_disputed=disputed,
            disputed_reason="Помещение совпадает, но неизвестно, работали ли другие сайты."
            if disputed else None,
            clarification_question="Не открывался только UComplex или другие сайты тоже не работали?"
            if disputed else None,
        ))
        _recompute_incident_state(db, incident_id, has_new_disputed=disputed or appeal.needs_review)
        _event(db, incident_id, "appeal_intake", external_ids=[normalized.external_id])
        return self._appeal_assignment(db, normalized.external_id)

    def _deliver(self, email: OutboxEmailOut) -> OutboxEmailOut:
        # Network I/O starts after the incident change and outbox entry are committed.
        status, error = deliver_email(email)
        if status != email.status:
            with self.db.transaction(write=True) as db:
                db.execute(
                    "UPDATE notifications_outbox SET status = ?, error_message = ? WHERE id = ?",
                    (status, error, email.id),
                )
        return email.model_copy(update={"status": status, "error_message": error})

    def notify(self, incident_id: int, recipient: str | None, trigger: TriggerType, note: str | None):
        normalized = mailbox(recipient)
        if recipient and recipient.strip() and normalized is None:
            raise WorkflowError(422, "VALIDATION_ERROR", "Укажите корректный адрес получателя.", field="recipient")
        with self.db.transaction(write=True) as db:
            row = _incident(db, incident_id)
            _guard_legacy_case(row)
            email = _record_email(db, row, trigger, normalized)
            _event(db, incident_id, "notify_email", "staff", note or "",
                   notification_id=email.id, trigger_type=trigger)
        return self._deliver(email)

    def outbox(self, incident_id: int | None):
        condition = " WHERE o.staff_only = 0 AND i.executive_owner_role IS NULL"
        if incident_id is not None:
            condition += " AND o.incident_id = ?"
        parameters = (incident_id,) if incident_id is not None else ()
        with self.db.transaction() as db:
            return [_outbox_email(row) for row in db.execute(OUTBOX_QUERY + condition + " ORDER BY o.id DESC", parameters)]

    def simulate_sla(self, incident_id: int):
        with self.db.transaction(write=True) as db:
            row = _incident(db, incident_id)
            _guard_legacy_case(row, mutation=True)
            previous_priority = row["priority"]
            priority = NEXT_PRIORITY[previous_priority]
            sla_note = ("Смоделировано нарушение SLA. Приоритет повышен." if priority != previous_priority
                        else "Смоделировано нарушение SLA. Приоритет уже максимальный.")
            _update_incident(db, incident_id, priority=priority, needs_human_review=True)
            updated = _incident(db, incident_id)
            email = _record_email(db, updated, "sla_breach")
            _event(db, incident_id, "sla_escalation", "staff", sla_note,
                   previous_priority=previous_priority, priority=priority, notification_id=email.id)
            incident = _detail(db, updated)
        return incident, self._deliver(email), sla_note

    def incidents(self, *, category=None, priority=None, status=None, intent_type=None,
                  department_id=None, only_groups=False, search=None, public_only=False):
        filters = {
            "category": category, "priority": priority, "status": status,
            "intent_type": intent_type, "recommended_department_id": department_id,
        }
        conditions = ["i.superseded_by IS NULL", "i.executive_owner_role IS NULL"]
        if public_only or search is not None or department_id is not None:
            conditions.append(PUBLIC_CASE)
        parameters = []
        for column, value in filters.items():
            if value is not None:
                conditions.append(f"i.{column} = ?")
                parameters.append(value)
        if only_groups:
            conditions.append("appeal_count > 1")
        with self.db.transaction() as db:
            rows = db.execute(
                INCIDENT_QUERY + " WHERE " + " AND ".join(conditions)
                + " ORDER BY i.is_safety_critical DESC,"
                  " CASE i.priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END ASC,"
                  " appeal_count DESC, i.id ASC",
                parameters,
            )
            return [
                IncidentSummary.model_validate(_legacy_summary(row)) for row in rows
                if not search or search.casefold() in " ".join(
                    row[field] or "" for field in ("title", "summary", "category", "building", "room")
                ).casefold()
            ]

    def incident(self, incident_id, role, *, follow_merge=False):
        with self.db.transaction() as db:
            row = _incident(db, incident_id, include_superseded=follow_merge)
            while row["superseded_by"] is not None:
                row = _incident(db, row["superseded_by"], include_superseded=True)
            if row["executive_owner_role"] and role != "student":
                raise _staff_forbidden()
            return _detail(db, row, role)

    def disputed_appeals(self) -> list[DisputedAppeal]:
        with self.db.transaction() as db:
            rows = db.execute("""
                SELECT a.id AS appeal_id, a.external_id, i.id AS incident_id,
                       i.title AS incident_title, a.timestamp, a.redacted_text AS text,
                       l.disputed_reason, l.clarification_question
                FROM incident_appeals l
                JOIN appeals a ON a.id = l.appeal_id
                JOIN incidents i ON i.id = l.incident_id
                WHERE l.is_disputed = 1 AND i.superseded_by IS NULL AND i.status <> 'resolved'
                  AND i.is_sensitive_conflict = 0 AND i.executive_owner_role IS NULL AND a.is_sensitive_conflict = 0
                ORDER BY a.id
            """)
            return [DisputedAppeal.model_validate(dict(row)) for row in rows]

    def appeal_assignment(self, external_id: str) -> AppealIntakeResult:
        with self.db.transaction() as db:
            return self._appeal_assignment(db, external_id)

    @staticmethod
    def _appeal_assignment(db, external_id: str) -> AppealIntakeResult:
        row = db.execute("""
            SELECT a.external_id, a.needs_review, a.id AS appeal_id, i.id AS incident_id,
                   CASE WHEN i.executive_owner_role IS NOT NULL THEN 'Конфиденциальное обращение'
                        ELSE i.title END AS incident_title, i.category, i.priority, i.intent_type,
                   i.status, i.is_safety_critical,
                   CASE WHEN i.executive_owner_role IS NOT NULL THEN '[]' ELSE i.rag_sources END AS rag_sources,
                   i.previous_incident_id, i.is_possible_recurrence
            FROM appeals a
            JOIN incident_appeals l ON l.appeal_id = a.id
            JOIN incidents i ON i.id = l.incident_id
            WHERE a.external_id = ? AND i.superseded_by IS NULL
        """, (external_id,)).fetchone()
        if row is None:
            raise WorkflowError(404, "NOT_FOUND", "Обращение не найдено.", external_id=external_id)
        return AppealIntakeResult.model_validate({
            **dict(row), "rag_sources": json.loads(row["rag_sources"]),
            "validation_decision": "needs_review" if row["needs_review"] else "valid",
        })

    def import_appeals(self, appeals: list[AppealIn], departments: list[DepartmentIn]):
        start = perf_counter()
        fixture_path = self.db.data_dir / "appeals.csv"
        demo_history = (
            len(appeals) >= 500 and all(appeal.data_origin == "synthetic_training_data" for appeal in appeals)
            and fixture_path.is_file()
            and sorted(appeals, key=lambda appeal: appeal.external_id)
            == sorted(pipeline.load_appeals_csv(fixture_path), key=lambda appeal: appeal.external_id)
        )
        with self.db.transaction(write=True) as db:
            upsert_departments(db, departments)
            known = {row["dedup_key"] for row in db.execute("SELECT dedup_key FROM appeals")}
            fresh = {}
            appeal_ids = {}
            pii_count = 0
            for appeal in appeals:
                normalized = normalize_appeal(appeal)
                if normalized.dedup_key in known:
                    continue
                known.add(normalized.dedup_key)
                appeal = appeal.model_copy(update={"external_id": normalized.external_id})
                fresh[appeal.external_id] = appeal
                pii_count += bool(normalized.pii_detected)
                appeal_ids[appeal.external_id] = _insert_appeal(db, appeal, normalized)

            llm_mode = "local_fallback"
            created = updated = 0
            if fresh:
                created, updated, llm_mode = self._analyze_import(db, fresh, appeal_ids, demo_history=demo_history)
            if demo_history:
                self._seed_demo_resolutions(db, {
                    appeal.external_id: (appeal.timestamp, appeal.text) for appeal in appeals
                })

        return ImportCsvResponse(
            imported=len(fresh),
            skipped_duplicates=len(appeals) - len(fresh),
            incidents_created=created,
            incidents_updated=updated,
            pii_redacted_count=pii_count,
            llm_mode=llm_mode,
            elapsed_ms=int((perf_counter() - start) * 1000),
        )

    @staticmethod
    def _name_demo_resolutions(db):
        cases = db.execute("""
            SELECT i.id, i.recommended_department_id, i.resolved_by_id
            FROM incidents i
            WHERE i.status = 'resolved' AND i.superseded_by IS NULL
              AND i.resolved_by_id LIKE 'demo-history-%' AND EXISTS (
                  SELECT 1 FROM incident_events e WHERE e.incident_id = i.id AND e.event_type = 'demo_history_completed'
              )
            ORDER BY i.recommended_department_id, coalesce(i.building = ?, 0) DESC, i.created_at, i.id
        """, (IMFIT_BUILDING,)).fetchall()
        groups = defaultdict(list)
        for case in cases:
            groups[case["recommended_department_id"]].append(case)
        for department, rows in groups.items():
            employees = DEMO_EMPLOYEES.get(department)
            if not employees:
                continue
            order = (0, 0, *range(1, len(employees))) if len(rows) >= 3 else tuple(range(len(employees)))
            for index, row in enumerate(rows):
                employee = order[index % len(order)]
                employee_id = f"demo-history-{department}-{employee + 1}"
                if row["resolved_by_id"] != employee_id:
                    db.execute("UPDATE incidents SET resolved_by_id = ?, resolved_by_name = ? WHERE id = ?",
                               (employee_id, f"{employees[employee]} (демо)", row["id"]))

    @staticmethod
    def _seed_demo_resolutions(db, fixture_members):
        if db.execute("SELECT 1 FROM incident_events WHERE event_type = 'demo_history_completed' LIMIT 1").fetchone():
            Repository._name_demo_resolutions(db)
            return
        incident_rows = db.execute("""
            SELECT i.*, d.name AS department_name
            FROM incidents i LEFT JOIN departments d ON d.id = i.recommended_department_id
            WHERE i.status = 'detected' AND i.superseded_by IS NULL
              AND i.assigned_to_id IS NULL AND i.locked_by_human = 0 AND i.is_sensitive_conflict = 0
              AND i.executive_owner_role IS NULL AND NOT EXISTS (
                  SELECT 1 FROM incident_events e WHERE e.incident_id = i.id
                  AND e.event_type NOT IN ('import', 'import_update', 'notify_email')
              )
        """).fetchall()
        members = defaultdict(list)
        for row in db.execute("""
            SELECT l.incident_id, a.external_id, a.timestamp, a.text, a.data_origin
            FROM incident_appeals l JOIN appeals a ON a.id = l.appeal_id
        """):
            members[row["incident_id"]].append(row)
        groups = defaultdict(list)
        for incident in incident_rows:
            samples = members[incident["id"]]
            if not samples or any(
                sample["data_origin"] != "synthetic_training_data"
                or fixture_members.get(sample["external_id"]) != (sample["timestamp"], sample["text"])
                for sample in samples
            ):
                continue
            dates = [datetime.fromisoformat(sample["timestamp"]) for sample in samples]
            first, last = min(dates), max(dates)
            db.execute("UPDATE incidents SET created_at = ? WHERE id = ?", (first.isoformat(), incident["id"]))
            if not incident["is_safety_critical"] and incident["priority"] != "critical":
                groups[_rector_unit(incident)].append((first, last, incident))

        eligible = sorted((case for cases in groups.values() for case in cases
                           if case[1] - case[0] <= timedelta(minutes=350)), key=lambda case: (case[0], case[2]["id"]))
        selected = {}
        # Demonstrate several contributors in each key service while using only existing demo cases.
        for dept in DEMO_EMPLOYEES:
            candidates = [case for case in eligible if case[2]["recommended_department_id"] == dept]
            if dept == "D12":
                candidates.sort(key=lambda case: case[2]["building"] != IMFIT_BUILDING)
            selected.update((case[2]["id"], case) for case in candidates[:3])
        covered = {_rector_unit(case[2]) for case in selected.values()}
        for case in eligible:
            group = _rector_unit(case[2])
            if group not in covered:
                selected[case[2]["id"]] = case
                covered.add(group)
        target = round(sum(map(len, groups.values())) * 0.28)
        for case in eligible:
            if len(selected) >= target:
                break
            selected.setdefault(case[2]["id"], case)

        for incident_id, (first, last, incident) in selected.items():
            dept = incident["recommended_department_id"]
            role = incident["department_name"] or "Ответственная служба ЧГУ"
            summary = DEMO_RESOLUTIONS.get(dept, "Обращение проверено. Вопрос решён, результат передан заявителю.")
            minutes = max(90 + incident_id * 37 % 271, (last - first).total_seconds() // 60 + 10)
            resolved = (first + timedelta(minutes=minutes)).isoformat()
            complexity = incident["priority"] if incident["priority"] in ("low", "high") else "medium"
            db.execute("""
                UPDATE incidents SET status = 'resolved', resolved_at = ?, updated_at = ?,
                    resolved_by_id = ?, resolved_by_name = ?, complexity_level = ?, resolution_summary = ?,
                    locked_by_human = 1
                WHERE id = ?
            """, (resolved, resolved, f"demo-history-{dept}", f"{role} (демо)", complexity, summary, incident_id))
            _event(db, incident_id, "demo_history_completed")
        Repository._name_demo_resolutions(db)

    def _analyze_import(self, db, fresh, appeal_ids, *, demo_history=False):
        departments = _department_rows(db)
        existing = [
            IncidentSummary.model_validate(_incident_fields(row))
            for row in db.execute(INCIDENT_QUERY + " WHERE i.superseded_by IS NULL ORDER BY i.id")
        ]
        eligible = db.execute("""
            SELECT a.*, l.incident_id
            FROM appeals a
            JOIN incident_appeals l ON l.appeal_id = a.id
            JOIN incidents i ON i.id = l.incident_id
            WHERE i.superseded_by IS NULL AND i.locked_by_human = 0 AND i.status = 'detected'
              AND i.executive_owner_role IS NULL
              AND NOT EXISTS (
                  SELECT 1 FROM incident_events e WHERE e.incident_id = i.id
                  AND e.event_type NOT IN ('import', 'import_update', 'notify_email')
              )
            ORDER BY a.id
        """).fetchall()
        prior = {row["external_id"]: row for row in eligible}
        member_counts = {incident.id: incident.appeal_count for incident in existing}
        appeal_ids.update({row["external_id"]: row["id"] for row in eligible})
        batch = pipeline.analyze_batch(
            [AppealIn.model_validate(dict(row)) for row in eligible] + list(fresh.values()),
            departments, existing, **({"use_llm": False} if demo_history else {}),
        )
        created = updated = 0
        deferred = []
        for draft in batch.incidents:
            new_ids = [link.external_id for link in draft.links if link.external_id in fresh]
            if not new_ids:
                continue
            old = [prior[link.external_id]["incident_id"] for link in draft.links
                   if link.external_id in prior]
            incident_id = old[0] if old else None
            # Keep existing incident boundaries when a batch would split or combine them.
            if old and (len(set(old)) != 1 or len(old) != member_counts[incident_id]):
                deferred.extend(fresh[external_id] for external_id in new_ids)
                continue
            target_id = _save_draft(db, draft, appeal_ids, incident_id)
            _event(db, target_id, "import" if incident_id is None else "import_update",
                   external_ids=new_ids)
            created += incident_id is None
            updated += incident_id is not None

        llm_mode = batch.llm_mode
        if deferred:
            separate = pipeline.analyze_batch(deferred, departments, existing, **({"use_llm": False} if demo_history else {}))
            if separate.llm_mode != "local_fallback":
                llm_mode = separate.llm_mode
            for draft in separate.incidents:
                incident_id = _save_draft(db, draft, appeal_ids)
                _event(db, incident_id, "import", external_ids=[link.external_id for link in draft.links])
                created += 1
        return created, updated, llm_mode

    def action(self, incident_id: int, request: StaffActionRequest) -> IncidentDetail:
        email = None
        with self.db.transaction(write=True) as db:
            row = _incident(db, incident_id)
            _guard_legacy_case(row, mutation=True)
            action = request.action
            result_id = incident_id
            fields = {}
            payload = request.model_dump(
                mode="json", exclude={"action", "actor_role", "note"}, exclude_none=True
            )
            if action == "confirm":
                fields.update(locked_by_human=True, is_hypothesis=False)
            elif action == "route":
                department_id = _require(request.department_id, "department_id")
                department = db.execute(
                    "SELECT data FROM departments WHERE id = ?", (department_id,)
                ).fetchone()
                if department is None:
                    raise WorkflowError(404, "NOT_FOUND", "Подразделение не найдено.",
                                        department_id=department_id)
                department = DepartmentIn.model_validate_json(department["data"])
                fields.update(
                    locked_by_human=True, status="routed",
                    recommended_department_id=department_id,
                    recommended_department_name=department.name,
                    recommended_action=f"Передано на проверку в {department.name}.",
                    related_department_ids=json.dumps(department.related_unit_ids, ensure_ascii=False),
                    related_units_note=department.related_units,
                    route_source_url=department.source_url,
                    route_is_conditional=department.is_conditional_route,
                    route_verification_note=department.verification_note,
                )
            elif action == "status_change":
                status = _require(request.status, "status")
                fields = _reopen_fields(row) if status == "reopened" else {"status": status}
            elif action == "reopen":
                fields = _reopen_fields(row)
            elif action == "escalate":
                fields["priority"] = NEXT_PRIORITY[row["priority"]]
                fields["needs_human_review"] = True
            elif action == "split_appeal":
                appeal_id = _require(request.appeal_id, "appeal_id")
                member = self._find_member(db, incident_id, appeal_id)
                if row["appeal_count"] < 2:
                    raise WorkflowError(409, "CONFLICT", "В карточке только одно обращение.")
                appeal = AppealIn.model_validate(dict(member))
                batch = pipeline.analyze_batch([appeal], _department_rows(db), [])
                new_id = _save_draft(db, batch.incidents[0], {appeal.external_id: appeal_id})
                _update_incident(db, new_id, locked_by_human=True)
                _event(db, new_id, "split_appeal", request.actor_role, request.note or "",
                       source_incident_id=incident_id, appeal_id=appeal_id)
                fields.update(locked_by_human=True)
                payload["created_incident_id"] = new_id
            elif action == "merge_into":
                result_id = _require(request.target_incident_id, "target_incident_id")
                if result_id == incident_id:
                    raise WorkflowError(409, "CONFLICT", "Выберите другую карточку для объединения.")
                target = _incident(db, result_id)
                _guard_legacy_case(target, mutation=True)
                db.execute(
                    """
                    UPDATE incident_appeals
                    SET incident_id = ?, link_reason = ?, similarity_score = 1,
                        is_disputed = 0, disputed_reason = NULL, clarification_question = NULL
                    WHERE incident_id = ?
                    """,
                    (result_id, "Объединено сотрудником", incident_id),
                )
                _update_incident(
                    db, result_id, locked_by_human=True,
                    priority=min((target["priority"], row["priority"]), key=PRIORITY_ORDER.get),
                    is_safety_critical=target["is_safety_critical"] or row["is_safety_critical"],
                    is_sensitive_conflict=target["is_sensitive_conflict"] or row["is_sensitive_conflict"],
                    needs_human_review=target["needs_human_review"] or row["needs_human_review"],
                )
                _event(db, result_id, "merge_into", request.actor_role, request.note or "",
                       source_incident_id=incident_id)
                fields.update(locked_by_human=True, superseded_by=result_id)

            _update_incident(db, incident_id, **fields)
            _event(db, incident_id, action, request.actor_role, request.note or "", **payload)
            updated = _incident(db, result_id)
            if action in ("route", "escalate"):
                email = _record_email(db, updated, action)
            detail = _detail(db, updated)
        if email is not None:
            self._deliver(email)
        return detail

    @staticmethod
    def _find_member(db, incident_id, appeal_id):
        for member in _members(db, incident_id):
            if member["id"] == appeal_id:
                return member
        raise WorkflowError(404, "NOT_FOUND", "Обращение не найдено в карточке.", appeal_id=appeal_id)

    def clarify(self, appeal_id: int, request: ClarificationRequest) -> ClarificationResponse:
        text = request.clarification_text.strip()
        if len(text) < 2:
            raise WorkflowError(422, "VALIDATION_ERROR", "Введите текст уточнения.",
                                field="clarification_text")
        with self.db.transaction(write=True) as db:
            link_row = db.execute(
                "SELECT incident_id FROM incident_appeals WHERE appeal_id = ?", (appeal_id,)
            ).fetchone()
            if link_row is None:
                raise WorkflowError(404, "NOT_FOUND", "Обращение не найдено.", appeal_id=appeal_id)
            incident_id = link_row["incident_id"]
            row = _incident(db, incident_id)
            _guard_legacy_case(row, mutation=True)
            member = self._find_member(db, incident_id, appeal_id)
            previous = member["clarification_answer"]
            if previous and (previous == text or previous.endswith("\n\n" + text)):
                detail = _detail(db, row)
                return ClarificationResponse(
                    action_applied="keep", explanation="Это уточнение уже сохранено.",
                    updated_incident=detail, graph=detail.graph,
                )

            appeal = AppealIn.model_validate(dict(member))
            redacted, _ = redact_pii(text)
            outcome = pipeline.reevaluate_clarification(
                appeal, redacted, _detail(db, row), _department_rows(db)
            )
            answer = f"{previous}\n\n{text}" if previous else text
            db.execute("UPDATE appeals SET clarification_answer = ? WHERE id = ?", (answer, appeal_id))
            fields = {}
            if not row["locked_by_human"]:
                if outcome.updated_incident_title is not None:
                    fields["title"] = outcome.updated_incident_title
                if outcome.updated_grouping_rationale is not None:
                    fields["grouping_rationale"] = outcome.updated_grouping_rationale

            new_id = None
            event_role = "staff" if request.source == "staff_edit" else "student"
            if outcome.action_suggested == "split_to_new":
                draft = outcome.new_incident_draft
                if draft is None:
                    raise ValueError("Core clarification split requires an incident draft")
                new_id = _save_draft(db, draft, {appeal.external_id: appeal_id})
                if row["appeal_count"] == 1:
                    fields["superseded_by"] = new_id
                _event(db, new_id, "clarification_split", event_role, outcome.explanation,
                       source_incident_id=incident_id, appeal_id=appeal_id, source=request.source)
            else:
                _put_link(db, incident_id, appeal_id, AppealLink(
                    external_id=appeal.external_id,
                    link_reason=outcome.updated_link_reason,
                    similarity_score=member["similarity_score"],
                    is_disputed=outcome.is_disputed,
                    disputed_reason=member["disputed_reason"] if outcome.is_disputed else None,
                    clarification_question=member["clarification_question"] if outcome.is_disputed else None,
                ))

            _update_incident(db, incident_id, **fields)
            _event(db, incident_id, "clarify", event_role, outcome.explanation,
                   action_applied=outcome.action_suggested, appeal_id=appeal_id,
                   source=request.source, created_incident_id=new_id)
            detail = _detail(db, _incident(db, incident_id, include_superseded=True))
            created = _detail(db, _incident(db, new_id)) if new_id else None
            return ClarificationResponse(
                action_applied=outcome.action_suggested,
                explanation=outcome.explanation,
                updated_incident=detail,
                created_incident=created,
                graph=detail.graph,
            )
