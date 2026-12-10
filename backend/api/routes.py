"""Public HTTP routes for the UniPulse workflow."""

import csv
import io
import json
from datetime import datetime
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from pydantic import BaseModel, StringConstraints, ValidationError

from backend.core import pipeline, rag
from backend.core.llm_gateway import get_gateway_config
from backend.core.normalizer import normalize_appeal
from backend.core.privacy import redact_pii
from backend.core.schemas import (
    AppealIn,
    BenchmarkOut,
    ClarificationRequest,
    ClarificationResponse,
    DepartmentIn,
    ImportCsvResponse,
    IncidentDetail,
    IncidentStatus,
    IncidentSummary,
    IntentType,
    PriorityLevel,
    RagSource,
    StaffActionRequest,
)
from backend.db.repository import AppealIntakeResult, DisputedAppeal, Repository, WorkflowError
from backend.services.email_notifier import OutboxEmailOut, TriggerType

router = APIRouter(prefix="/api")


def repository(request: Request) -> Repository:
    return request.app.state.repository


Repo = Annotated[Repository, Depends(repository)]


class AppealIntakeRequest(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3)]
    building: str | None = None
    room: str | None = None
    is_anonymous: bool = False
    source: str = "ucomplex_widget"
    attachment_name: str | None = None


class NotifyRequest(BaseModel):
    recipient: str | None = None
    trigger_type: TriggerType = "manual"
    note: str | None = None


class SlaSimulationOut(BaseModel):
    incident: IncidentDetail
    notification: OutboxEmailOut
    sla_note: str


def _csv_rows(content: bytes, required: set[str]):
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    if not required.issubset(reader.fieldnames or []):
        raise WorkflowError(422, "VALIDATION_ERROR", "Проверьте названия столбцов CSV.",
                            required_columns=sorted(required))
    for row in reader:
        if None in row:
            raise WorkflowError(422, "VALIDATION_ERROR", "Лишние значения в строке CSV.",
                                line=reader.line_num)
        yield reader.line_num, {key: (value or "").strip() for key, value in row.items()}


def _parse_appeals(content: bytes):
    appeals = []
    for line, row in _csv_rows(content, {"timestamp", "text"}):
        if not row["text"]:
            raise WorkflowError(422, "VALIDATION_ERROR", "Текст обращения отсутствует.",
                                line=line, field="text")
        try:
            appeals.append(AppealIn(
                external_id=row.get("external_id", ""),
                timestamp=row["timestamp"],
                text=row["text"],
                building=row.get("building") or row.get("location") or None,
                room=row.get("room") or None,
                source=row.get("source") or "csv",
                is_anonymous=row.get("is_anonymous") or False,
            ))
        except ValidationError as error:
            raise WorkflowError(422, "VALIDATION_ERROR", "Некорректное обращение в CSV.",
                                line=line) from error
    return appeals


def _parse_departments(content: bytes):
    departments = []
    for line, row in _csv_rows(content, {"id", "name"}):
        if not row["id"] or not row["name"]:
            raise WorkflowError(422, "VALIDATION_ERROR", "Укажите ID и название подразделения.",
                                line=line)
        try:
            departments.append(DepartmentIn(
                id=row["id"],
                name=row["name"],
                area=row.get("area", ""),
                categories=[item.strip() for item in row.get("categories", "").split("|") if item.strip()],
                keywords=[item.strip() for item in row.get("keywords", "").split(",") if item.strip()],
                escalation_contact=row.get("escalation_contact") or None,
                is_demo=row.get("is_demo") or True,
            ))
        except ValidationError as error:
            raise WorkflowError(422, "VALIDATION_ERROR", "Некорректное подразделение в CSV.",
                                line=line) from error
    return departments


@router.get("/health")
def health():
    return {"status": "ok", "llm_mode": get_gateway_config().active_mode()}


@router.get("/departments")
def departments(repo: Repo) -> list[DepartmentIn]:
    return repo.departments()


@router.post("/import/csv")
def import_csv(
    request: Request,
    repo: Repo,
    use_demo: bool = False,
    demo_set: Literal["5", "350"] = "350",
    appeals_file: Annotated[UploadFile | None, File()] = None,
    departments_file: Annotated[UploadFile | None, File()] = None,
) -> ImportCsvResponse:
    if appeals_file is None and not use_demo:
        raise WorkflowError(422, "VALIDATION_ERROR", "Загрузите файл обращений или выберите демо.",
                            field="appeals_file")
    try:
        if use_demo:
            filename = "appeals_demo5.csv" if demo_set == "5" else "appeals.csv"
            content = (request.app.state.data_dir / filename).read_bytes()
        else:
            content = appeals_file.file.read()
        appeals = _parse_appeals(content)
        uploaded_departments = _parse_departments(departments_file.file.read()) if departments_file else []
    except (UnicodeDecodeError, csv.Error) as error:
        raise WorkflowError(422, "VALIDATION_ERROR", "Проверьте формат CSV и кодировку UTF-8.") from error
    return repo.import_appeals(appeals, uploaded_departments)


@router.post("/demo/reset")
def reset_demo(repo: Repo):
    repo.reset_incidents()
    return {"status": "ok"}


@router.get("/incidents")
def incidents(
    repo: Repo,
    category: str | None = None,
    priority: PriorityLevel | None = None,
    status: IncidentStatus | None = None,
    intent_type: IntentType | None = None,
    department_id: str | None = None,
    only_groups: bool = False,
    search: str | None = None,
) -> list[IncidentSummary]:
    return repo.incidents(
        category=category, priority=priority, status=status, intent_type=intent_type,
        department_id=department_id, only_groups=only_groups, search=search,
    )


@router.get("/incidents/{incident_id}")
def incident(
    incident_id: int,
    repo: Repo,
    role: Literal["student", "staff", "executive"] = "staff",
    follow_merge: bool = False,
) -> IncidentDetail:
    return repo.incident(incident_id, role, follow_merge=follow_merge)


@router.post("/incidents/{incident_id}/actions")
def incident_action(incident_id: int, action: StaffActionRequest, repo: Repo) -> IncidentDetail:
    return repo.action(incident_id, action)


@router.post("/incidents/{incident_id}/notify")
def notify_incident(incident_id: int, repo: Repo, payload: NotifyRequest | None = None) -> OutboxEmailOut:
    payload = payload or NotifyRequest()
    return repo.notify(incident_id, payload.recipient, payload.trigger_type, payload.note)


@router.get("/notifications/outbox")
def notifications_outbox(repo: Repo, incident_id: int | None = None) -> list[OutboxEmailOut]:
    return repo.outbox(incident_id)


@router.post("/incidents/{incident_id}/sla/simulate")
def simulate_sla(incident_id: int, repo: Repo) -> SlaSimulationOut:
    incident, notification, sla_note = repo.simulate_sla(incident_id)
    return SlaSimulationOut(incident=incident, notification=notification, sla_note=sla_note)

@router.get("/kb/suggest")
def suggest_kb(q: str, limit: Annotated[int, Query(ge=1)] = 2) -> list[RagSource]:
    q = q.strip()
    if len(q) < 3:
        return []
    q, _ = redact_pii(q)
    kb = rag.get_kb()
    top_k = min(limit, 4)
    sources = kb.search(q, top_k=top_k)
    if 0 < len(sources) < top_k:
        # A category match can surface related guidance when lexical recall is sparse.
        category = normalize_appeal(AppealIn(external_id="", timestamp="", text=q)).category
        seen = {source.doc_id for source in sources}
        sources.extend(source for source in kb.search(q, category=category, top_k=top_k)
                       if source.doc_id not in seen)
    return sources[:top_k]


@router.get("/appeals/disputed")
def disputed_appeals(repo: Repo) -> list[DisputedAppeal]:
    return repo.disputed_appeals()


@router.post("/appeals/intake")
def intake_appeal(payload: AppealIntakeRequest, repo: Repo) -> AppealIntakeResult:
    text = payload.text
    if payload.attachment_name:
        filename = payload.attachment_name.replace("\\", "/").rsplit("/", 1)[-1]
        filename = " ".join(filename.split())
        if filename:
            text = f"{text}\n\nФото: {filename}"
    appeal = AppealIn(
        external_id=f"#UC-{uuid4().hex.upper()}",
        timestamp=datetime.now().isoformat(timespec="seconds"),
        text=text,
        building=payload.building,
        room=payload.room,
        source=payload.source,
        is_anonymous=payload.is_anonymous,
    )
    repo.import_appeals([appeal], [])
    return repo.appeal_assignment(appeal.external_id)


@router.post("/appeals/{appeal_id}/clarify")
def clarify(appeal_id: int, clarification: ClarificationRequest, repo: Repo) -> ClarificationResponse:
    return repo.clarify(appeal_id, clarification)


@router.get("/analytics/summary")
def analytics_summary(repo: Repo):
    items = repo.incidents()

    def counts(field):
        result = {}
        for item in items:
            value = getattr(item, field)
            result[value] = result.get(value, 0) + 1
        return result

    return {
        "total_incidents": len(items),
        "total_appeals": sum(item.appeal_count for item in items),
        "grouped_incidents": sum(item.appeal_count > 1 for item in items),
        "safety_critical_incidents": sum(item.is_safety_critical for item in items),
        "disputed_incidents": sum(item.has_disputed_links for item in items),
        "by_category": counts("category"),
        "by_priority": counts("priority"),
        "by_status": counts("status"),
        "by_intent_type": counts("intent_type"),
        "by_department": counts("recommended_department_id"),
    }


@router.get("/benchmark/run")
def benchmark(request: Request) -> BenchmarkOut:
    data_dir = request.app.state.data_dir
    return pipeline.run_benchmark(str(data_dir / "benchmark_gold.csv"), str(data_dir / "departments.csv"))


def _csv_cell(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
        return "'" + value
    return value


@router.get("/export/incidents")
def export_incidents(repo: Repo, format: Literal["csv", "json"] = "csv"):
    items = [item.model_dump(mode="json") for item in repo.incidents()]
    headers = {"Content-Disposition": f'attachment; filename="incidents.{format}"'}
    if format == "json":
        return Response(json.dumps(items, ensure_ascii=False), media_type="application/json; charset=utf-8", headers=headers)
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(IncidentSummary.model_fields))
    writer.writeheader()
    for item in items:
        writer.writerow({field: _csv_cell(value) for field, value in item.items()})
    return Response(output.getvalue(), media_type="text/csv; charset=utf-8", headers=headers)
