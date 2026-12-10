"""Transactional persistence for the P0 incident workflow."""

import json
from time import perf_counter
from uuid import uuid4

from pydantic import BaseModel

from backend.core import pipeline
from backend.core.normalizer import normalize_appeal
from backend.core.privacy import redact_pii
from backend.core.schemas import (
    AppealDetail,
    AppealIn,
    AppealLink,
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
)
from backend.services import sql_agent
from backend.services.email_notifier import (
    OutboxEmailOut,
    TriggerType,
    build_email,
    deliver_email,
    email_title,
    mailbox,
    resolve_recipient,
)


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
PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
NEXT_PRIORITY = {"low": "medium", "medium": "high", "high": "critical", "critical": "critical"}
OUTBOX_QUERY = """
SELECT o.*, i.category, i.is_sensitive_conflict
FROM notifications_outbox o JOIN incidents i ON i.id = o.incident_id
"""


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


def _members(db, incident_id):
    return db.execute(MEMBERS_QUERY, (incident_id,)).fetchall()


def _department_rows(db):
    return [DepartmentIn.model_validate_json(row["data"])
            for row in db.execute("SELECT data FROM departments ORDER BY rowid")]


def _detail(db, row, role="staff"):
    fields = dict(row)
    if role == "student":
        return IncidentDetail.model_validate({
            "id": row["id"],
            "cluster_key": "",
            "title": "Обращение",
            "category": "",
            "intent_type": "incident",
            "priority": "low",
            "confidence": 0.0,
            "appeal_count": 0,
            "status": row["status"],
            "summary": f"Обращение относится к категории «{row['category']}».",
            "grouping_rationale": "",
            "recommended_action": "",
            "recommended_department_id": "",
            "recommended_department_name": "",
            "role_notice": "Студенту доступны статус и краткая сводка по категории обращения.",
        })

    members = _members(db, row["id"])
    appeals = []
    protected_content = False
    for member in members:
        data = dict(member)
        data["pii_detected"] = json.loads(data["pii_detected"])
        if role == "executive":
            protected = member["is_anonymous"] or member["is_sensitive_conflict"]
            protected_content |= bool(protected)
            data["text"] = "" if protected else data["redacted_text"]
            data["clarification_answer"] = None
            if protected:
                data.update(redacted_text="", pii_detected=[], building=None, room=None, link_reason=None,
                            disputed_reason=None, clarification_question=None)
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
        row["recommended_department_name"], row["priority"] == "critical",
        [appeal.model_dump() for appeal in appeals],
    ) if appeals else EvidenceGraph()

    if role == "staff":
        events = [
            IncidentEventOut.model_validate(dict(event) | {"payload": json.loads(event["payload"])})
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


def _draft_fields(draft: IncidentDraft):
    values = draft.model_dump(mode="json", exclude={"links", "graph"})
    values["rag_sources"] = json.dumps(values["rag_sources"], ensure_ascii=False)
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


class Repository:
    def __init__(self, db):
        self.db = db

    def departments(self):
        with self.db.transaction() as db:
            return _department_rows(db)

    def executive_analytics(self):
        with self.db.transaction() as db:
            totals = db.execute(f"""
                SELECT (SELECT COUNT(*) FROM appeals) AS total_appeals,
                       COUNT(*) AS total_incidents,
                       COUNT(*) FILTER (WHERE appeal_count > 1) AS grouped_incidents,
                       COUNT(*) FILTER (WHERE is_safety_critical = 1) AS safety_critical_incidents,
                       COUNT(*) FILTER (WHERE has_disputed_links) AS disputed_incidents,
                       COUNT(*) FILTER (WHERE {sql_agent.REOPENED}) AS reopened_incidents,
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
                WHERE {sql_agent.REOPENED} OR appeal_count >= 3
                ORDER BY reopen_count DESC, appeal_count DESC, id LIMIT 8
            """
            queries = {
                "by_category": sql_agent.BY_CATEGORY,
                "by_department": sql_agent.BY_DEPARTMENT,
                "by_building": sql_agent.BY_BUILDING + " LIMIT 8",
                "by_intent": sql_agent.BY_INTENT,
                "recurring": recurring,
            }
            return {"totals": dict(totals)} | {
                name: [dict(row) for row in db.execute(query)]
                for name, query in queries.items()
            }

    def reset_incidents(self):
        with self.db.transaction(write=True) as db:
            db.execute("DELETE FROM notifications_outbox")
            db.execute("DELETE FROM incident_events")
            db.execute("DELETE FROM incident_appeals")
            db.execute("UPDATE incidents SET superseded_by = NULL")
            db.execute("DELETE FROM incidents")
            db.execute("DELETE FROM appeals")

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
            email = _record_email(db, _incident(db, incident_id), trigger, normalized)
            _event(db, incident_id, "notify_email", "staff", note or "",
                   notification_id=email.id, trigger_type=trigger)
        return self._deliver(email)

    def outbox(self, incident_id: int | None):
        condition = " WHERE o.incident_id = ?" if incident_id is not None else ""
        parameters = (incident_id,) if incident_id is not None else ()
        with self.db.transaction() as db:
            return [_outbox_email(row) for row in db.execute(OUTBOX_QUERY + condition + " ORDER BY o.id DESC", parameters)]

    def simulate_sla(self, incident_id: int):
        with self.db.transaction(write=True) as db:
            row = _incident(db, incident_id)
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
                  department_id=None, only_groups=False, search=None):
        filters = {
            "category": category, "priority": priority, "status": status,
            "intent_type": intent_type, "recommended_department_id": department_id,
        }
        conditions = ["i.superseded_by IS NULL"]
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
                IncidentSummary.model_validate(dict(row)) for row in rows
                if not search or search.casefold() in " ".join(
                    row[field] or "" for field in ("title", "summary", "category", "building", "room")
                ).casefold()
            ]

    def incident(self, incident_id, role, *, follow_merge=False):
        with self.db.transaction() as db:
            row = _incident(db, incident_id, include_superseded=follow_merge)
            while row["superseded_by"] is not None:
                row = _incident(db, row["superseded_by"], include_superseded=True)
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
                ORDER BY a.id
            """)
            return [DisputedAppeal.model_validate(dict(row)) for row in rows]

    def appeal_assignment(self, external_id: str) -> AppealIntakeResult:
        with self.db.transaction() as db:
            row = db.execute("""
                SELECT a.external_id, a.id AS appeal_id, i.id AS incident_id,
                       i.title AS incident_title, i.category, i.priority, i.intent_type,
                       i.status, i.is_safety_critical, i.rag_sources
                FROM appeals a
                JOIN incident_appeals l ON l.appeal_id = a.id
                JOIN incidents i ON i.id = l.incident_id
                WHERE a.external_id = ? AND i.superseded_by IS NULL
            """, (external_id,)).fetchone()
            if row is None:
                raise WorkflowError(404, "NOT_FOUND", "Обращение не найдено.", external_id=external_id)
            return AppealIntakeResult.model_validate({
                **dict(row), "rag_sources": json.loads(row["rag_sources"]),
            })

    def import_appeals(self, appeals: list[AppealIn], departments: list[DepartmentIn]):
        start = perf_counter()
        with self.db.transaction(write=True) as db:
            db.executemany(
                """
                INSERT INTO departments (id, name, data) VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET name = excluded.name, data = excluded.data
                """,
                ((d.id, d.name, d.model_dump_json()) for d in departments),
            )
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
                appeal_ids[appeal.external_id] = _insert(db, "appeals", {
                    "dedup_key": normalized.dedup_key,
                    "external_id": appeal.external_id,
                    "timestamp": appeal.timestamp,
                    "text": appeal.text,
                    "redacted_text": normalized.redacted_text,
                    "pii_detected": json.dumps(normalized.pii_detected, ensure_ascii=False),
                    "building": normalized.building,
                    "room": normalized.room,
                    "category": normalized.category,
                    "intent_type": normalized.intent_type,
                    "source": appeal.source,
                    "is_anonymous": appeal.is_anonymous,
                    "is_safety_critical": normalized.is_safety_critical,
                    "is_sensitive_conflict": normalized.is_sensitive_conflict,
                })

            llm_mode = "local_fallback"
            created = updated = 0
            if fresh:
                created, updated, llm_mode = self._analyze_import(db, fresh, appeal_ids)

        return ImportCsvResponse(
            imported=len(fresh),
            skipped_duplicates=len(appeals) - len(fresh),
            incidents_created=created,
            incidents_updated=updated,
            pii_redacted_count=pii_count,
            llm_mode=llm_mode,
            elapsed_ms=int((perf_counter() - start) * 1000),
        )

    def _analyze_import(self, db, fresh, appeal_ids):
        departments = _department_rows(db)
        existing = [
            IncidentSummary.model_validate(dict(row))
            for row in db.execute(INCIDENT_QUERY + " WHERE i.superseded_by IS NULL ORDER BY i.id")
        ]
        eligible = db.execute("""
            SELECT a.*, l.incident_id
            FROM appeals a
            JOIN incident_appeals l ON l.appeal_id = a.id
            JOIN incidents i ON i.id = l.incident_id
            WHERE i.superseded_by IS NULL AND i.locked_by_human = 0 AND i.status = 'detected'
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
            departments, existing,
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
            separate = pipeline.analyze_batch(deferred, departments, existing)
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
                    "SELECT name FROM departments WHERE id = ?", (department_id,)
                ).fetchone()
                if department is None:
                    raise WorkflowError(404, "NOT_FOUND", "Подразделение не найдено.",
                                        department_id=department_id)
                fields.update(
                    locked_by_human=True, status="routed",
                    recommended_department_id=department_id,
                    recommended_department_name=department["name"],
                    recommended_action=f"Передано на проверку в {department['name']}.",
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
