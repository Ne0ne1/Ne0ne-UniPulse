"""Public HTTP routes for the UniPulse workflow."""

import csv
import io
import json
from datetime import datetime
from threading import Lock
from typing import Annotated, Iterable, Literal, get_args
from urllib.parse import urlsplit
from uuid import uuid4
from weakref import WeakKeyDictionary

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError, field_validator, model_validator

from backend.api.staff_routes import router as staff_router
from backend.core import assistant, pipeline, rag, security
from backend.core.llm_gateway import get_gateway_config
from backend.core.normalizer import normalize_appeal
from backend.core.privacy import redact_pii
from backend.core.schemas import (
    AppealIn,
    AppealPreviewOut,
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantResolution,
    BenchmarkOut,
    ClarificationContext,
    ClarificationRequest,
    ClarificationResponse,
    DepartmentIn,
    ImportCsvResponse,
    IncidentDetail,
    IncidentStatus,
    IncidentSummary,
    IntakeChannel,
    IntentType,
    LLMMode,
    PriorityLevel,
    RagSource,
    SecurityGuards,
    SecurityStatusOut,
    StaffActionRequest,
    ValidationResult,
)
from backend.db.repository import (
    AppealIntakeResult,
    CampusPulseItem,
    DisputedAppeal,
    IncidentMatch,
    Repository,
    WorkflowError,
)
from backend.services import sql_agent
from backend.services.email_notifier import OutboxEmailOut, TriggerType, mailbox

router = APIRouter(prefix="/api")
router.include_router(staff_router)
_settings_lock = Lock()
_provider_profiles = WeakKeyDictionary()


def repository(request: Request) -> Repository:
    return request.app.state.repository


Repo = Annotated[Repository, Depends(repository)]


class AppealPreviewRequest(ClarificationContext):
    text: str
    building: str | None = None
    room: str | None = None
    author_role: str = "student"

    @field_validator("text")
    @classmethod
    def trim_normal_input(cls, value: str):
        return value.strip() if len(value) <= security.MAX_TEXT_LENGTH else value

    @model_validator(mode="after")
    def legacy_single_letter(self):
        uses_dialog = self.model_fields_set.intersection(ClarificationContext.model_fields)
        if not uses_dialog and len(self.text) == 1 and self.text.isalpha():
            raise ValueError("Слишком короткий текст обращения")
        return self


class AppealIntakeRequest(AppealPreviewRequest):
    force_ticket: bool = False
    channel: str = "mobile_form"
    is_anonymous: bool = False
    source: str = "ucomplex_widget"
    attachment_name: str | None = None
    applicant_email: str | None = None

    @field_validator("applicant_email")
    @classmethod
    def valid_applicant_email(cls, value: str | None):
        if value is not None and (len(value) > 254 or mailbox(value) is None):
            raise ValueError("Укажите корректный email заявителя.")
        return value


class AppealPreviewResponse(AppealPreviewOut):
    matching_incident: IncidentMatch | None = None


class IncidentJoinRequest(BaseModel):
    author_role: str = "student"
    channel: str = "mobile_form"
    comment: str | None = None


class NotifyRequest(BaseModel):
    recipient: str | None = None
    trigger_type: TriggerType = "manual"
    note: str | None = None


class SlaSimulationOut(BaseModel):
    incident: IncidentDetail
    notification: OutboxEmailOut
    sla_note: str


class LLMSettingsRequest(BaseModel):
    provider: LLMMode
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None


class AnalyticsQuestion(BaseModel):
    question: str

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str):
        if len(value) > security.MAX_TEXT_LENGTH:
            return value
        if len(value.strip()) < 3:
            raise ValueError("Слишком короткий вопрос")
        return value.strip()


def _guard(
    request: Request, repo: Repository, texts: Iterable[str | None], channel: str,
) -> JSONResponse | None:
    ip = request.client.host if request.client else "unknown"
    if not repo.rate_limiter.allow(ip, request.scope["route"].path):
        return JSONResponse({"detail": security.RATE_MESSAGE}, status_code=429, headers={"Retry-After": "60"})
    for text in texts:
        if text and (blocked := security.check_input(text)):
            # Avoid running regex-based PII masking on unbounded payloads.
            snippet = text if len(text) <= 8192 else "[Слишком длинное сообщение]"
            repo.log_filtered(AppealIn(text=snippet, channel=channel, timestamp="", external_id=""), blocked)
            return JSONResponse(sql_agent.refusal(blocked) if channel == "analytics_ask" else blocked.model_dump())
    return None


def _appeal_inputs(payload: AppealPreviewRequest):
    yield payload.text
    if payload.clarification_history:
        yield "\n".join([*payload.clarification_history, payload.text])
    yield payload.building
    yield payload.room
    yield payload.author_role
    if isinstance(payload, AppealIntakeRequest):
        yield payload.attachment_name
        yield payload.channel
        yield payload.source


def _csv_rows(content: bytes, *required: tuple[str, ...]):
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        decoded = content.decode("cp1251")
    for delimiter in (",", ";"):
        reader = csv.DictReader(io.StringIO(decoded, newline=""), delimiter=delimiter, strict=True)
        try:
            headers = [field.strip().lower() for field in reader.fieldnames or []]
        except csv.Error:
            continue
        if all(any(name in headers for name in aliases) for aliases in required):
            reader.fieldnames = headers
            break
    else:
        raise WorkflowError(422, "VALIDATION_ERROR", "Проверьте названия столбцов CSV.",
                            required_columns=["/".join(aliases) for aliases in required])
    for row in reader:
        if None in row:
            raise WorkflowError(422, "VALIDATION_ERROR", "Лишние значения в строке CSV.",
                                line=reader.line_num)
        yield reader.line_num, {key: (value or "").strip() for key, value in row.items()}


def _parse_appeals(content: bytes):
    appeals = []
    for line, row in _csv_rows(
        content,
        ("created_at", "timestamp", "datetime", "date", "дата", "время"),
        ("text", "message", "appeal_text", "текст", "текст обращения", "обращение"),
    ):
        text_val = (row.get("text") or row.get("message") or row.get("appeal_text")
                    or row.get("текст") or row.get("текст обращения") or row.get("обращение") or "")
        if not text_val:
            raise WorkflowError(422, "VALIDATION_ERROR", "Текст обращения отсутствует.",
                                line=line, field="text")
        ts_val = (row.get("created_at") or row.get("timestamp") or row.get("datetime")
                  or row.get("date") or row.get("дата") or row.get("время") or "")
        if not ts_val:
            raise WorkflowError(422, "VALIDATION_ERROR", "Укажите дату обращения.", line=line)
        normalized = {**row, "text": text_val, "created_at": ts_val}
        if not (normalized.get("appeal_id") or normalized.get("external_id") or normalized.get("id")):
            normalized["appeal_id"] = normalized.get("№") or f"#{line - 1:03d}"
        appeals.append(pipeline.parse_appeal_row(normalized))
    return appeals


def _parse_departments(content: bytes):
    departments = []
    for line, row in _csv_rows(content, ("department_id", "id"), ("department_name", "name")):
        department = pipeline.parse_department_row(row)
        if not department.id or not department.name:
            raise WorkflowError(422, "VALIDATION_ERROR", "Укажите ID и название подразделения.",
                                line=line)
        departments.append(department)
    return departments


@router.get("/health")
def health():
    return {"status": "ok", "llm_mode": get_gateway_config().active_mode()}


def _endpoint_origin(url: str):
    try:
        parts = urlsplit(url)
        if (parts.scheme in {"http", "https"} and parts.hostname and not parts.username
                and parts.password is None and not parts.query and not parts.fragment):
            return parts.scheme, parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        pass
    raise WorkflowError(422, "VALIDATION_ERROR", "Укажите адрес API без учётных данных.", field="base_url")


@router.get("/settings/llm")
def llm_settings():
    with _settings_lock:
        return get_gateway_config().to_public_dict()


@router.post("/settings/llm")
def update_llm_settings(payload: LLMSettingsRequest):
    with _settings_lock:
        config = get_gateway_config()
        profiles = _provider_profiles.setdefault(config, {})
        current_provider = config.provider
        # A key supplied through the environment may be present even in offline mode.
        if current_provider == "local_fallback" and config.api_key:
            profiles.setdefault("gemini", (config.base_url, config.model, config.api_key))
        profiles[current_provider] = (config.base_url, config.model, config.api_key)
        saved_url, saved_model, saved_key = profiles.get(payload.provider, (None, None, ""))
        base_url = payload.base_url or saved_url
        api_key = saved_key if payload.api_key is None else payload.api_key
        if payload.base_url is not None:
            origin = _endpoint_origin(payload.base_url)
            if payload.api_key is None and saved_key and origin != _endpoint_origin(saved_url):
                api_key = ""
        model = payload.model if payload.model is not None else saved_model
        for secret in filter(None, (api_key, config.api_key, saved_key)):
            if secret in (base_url or "") or secret in (model or ""):
                raise WorkflowError(422, "VALIDATION_ERROR", "Ключ API должен быть указан отдельно.", field="api_key")
        return config.update(provider=payload.provider, base_url=base_url, model=model, api_key=api_key)


@router.get("/departments")
def departments(repo: Repo) -> list[DepartmentIn]:
    return repo.departments()


@router.post("/import/csv")
def import_csv(
    request: Request,
    repo: Repo,
    use_demo: bool = False,
    demo_set: Literal["5", "350", "500"] = "500",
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
    except (UnicodeDecodeError, csv.Error, ValidationError) as error:
        raise WorkflowError(422, "VALIDATION_ERROR", "Проверьте формат CSV и кодировку UTF-8 или CP1251.") from error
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


@router.post("/appeals/preview", response_model=AppealPreviewResponse | ValidationResult)
def preview_appeal(payload: AppealPreviewRequest, repo: Repo, request: Request):
    if denied := _guard(request, repo, _appeal_inputs(payload), "preview"):
        return denied
    appeal = AppealIn(external_id="", timestamp="", **payload.model_dump())
    is_faq = assistant.is_self_service_faq(payload.text)
    preview, match = repo.preview_appeal(appeal, use_llm=not is_faq)
    if is_faq:
        match = None
    return AppealPreviewResponse(**preview.model_dump(), matching_incident=match)


@router.get("/campus/pulse")
def campus_pulse(repo: Repo) -> list[CampusPulseItem]:
    return repo.campus_pulse()


@router.post("/incidents/{incident_id}/join")
def join_incident(incident_id: int, repo: Repo, payload: IncidentJoinRequest | None = None) -> AppealIntakeResult:
    payload = payload or IncidentJoinRequest()
    appeal = AppealIn(
        external_id=f"#UC-{uuid4().hex.upper()}",
        timestamp=datetime.now().isoformat(timespec="seconds"),
        text=(payload.comment or "").strip() or "Подтверждаю актуальность проблемы (+1 через Пульс кампуса)",
        author_role=payload.author_role,
        channel=payload.channel,
        source=payload.channel,
    )
    result = repo.join_incident(incident_id, appeal)
    repo.publish_case_event(incident_id, "queue_updated")
    return result


@router.post("/assistant/chat", response_model=AssistantChatResponse | ValidationResult)
def assistant_chat(payload: AssistantChatRequest, repo: Repo, request: Request):
    inputs = (payload.question, payload.topic_context, *(message.text for message in payload.history))
    if denied := _guard(request, repo, inputs, "assistant_chat"):
        return denied
    return assistant.chat(payload)


@router.post("/assistant/resolved")
def assistant_resolved(repo: Repo, payload: AssistantResolution | None = None):
    return {"self_resolved_faq_count": repo.record_resolution(payload or AssistantResolution())}


@router.post("/appeals/intake", response_model=AppealIntakeResult | AssistantChatResponse | ValidationResult)
def intake_appeal(payload: AppealIntakeRequest, repo: Repo, request: Request):
    channel = payload.channel if payload.channel in get_args(IntakeChannel) else "intake"
    if denied := _guard(request, repo, _appeal_inputs(payload), channel):
        return denied
    appeal = AppealIn(
        external_id=f"#UC-{uuid4().hex.upper()}",
        timestamp=datetime.now().isoformat(timespec="seconds"),
        **payload.model_dump(exclude={"attachment_name", "force_ticket"}),
    )
    topic = assistant.topic_for(payload.text)
    validation = pipeline.validate_appeal(appeal, use_llm=not topic and not payload.force_ticket)
    if validation.validation_decision in ("reject_noise", "reject_offtopic", "reject_security"):
        repo.log_filtered(appeal, validation)
        return validation
    protected = validation.reason_code in ("safety", "sensitive")
    complaint = bool(topic and assistant.is_complaint(payload.text))
    if (topic and not protected and not payload.force_ticket and not payload.confirmed_formulation
            and not payload.clarification_history and assistant.is_self_service_faq(payload.text)):
        guide = assistant.answer(payload.text, topic)
        if guide:
            return AssistantChatResponse(assistant_answer=guide)
    if not (payload.force_ticket or complaint) and validation.validation_decision in (
        "needs_clarification", "ready_to_confirm"
    ):
        return validation
    text = payload.text
    if payload.clarification_history and not payload.confirmed_formulation:
        text = "\n".join([*payload.clarification_history, text])
    if payload.attachment_name:
        filename = payload.attachment_name.replace("\\", "/").rsplit("/", 1)[-1]
        filename = " ".join(filename.split())
        if filename:
            text = f"{text}\n\nФото: {filename}"
    appeal.text = text
    appeal.needs_review = validation.needs_review
    context = assistant.routing_context(payload.text, topic) if payload.force_ticket and not protected else ""
    result = repo.intake_appeal(appeal, use_llm=not validation.reason_code and not topic, routing_context=context)
    repo.publish_case_event(result.incident_id, "queue_updated")
    if topic and not protected:
        result.assistant_answer = assistant.answer(payload.text, topic, ticket=True)
    return result


@router.post("/appeals/{appeal_id}/clarify")
def clarify(appeal_id: int, clarification: ClarificationRequest, repo: Repo) -> ClarificationResponse:
    return repo.clarify(appeal_id, clarification)


@router.get("/analytics/filtered-noise")
def filtered_noise(repo: Repo, limit: int = Query(50, ge=1, le=500)):
    return repo.filtered_noise(limit)


@router.get("/security/status")
def security_status(repo: Repo) -> SecurityStatusOut:
    config = get_gateway_config().to_public_dict()
    limiter = repo.rate_limiter
    return SecurityStatusOut(
        privacy_mode=config["privacy_mode"], llm_provider=config["provider"],
        blocked_injections_count=repo.blocked_injections_count(),
        filtered_noise_count=repo.filtered_noise_count(),
        rate_limited_count=limiter.rate_limited_count,
        guards=SecurityGuards(max_text_length=security.MAX_TEXT_LENGTH, rate_limit_per_min=limiter.limit,
                              rate_limit_enabled=limiter.enabled),
        recent_security_events=repo.recent_security_events(),
    )


@router.get("/analytics/summary")
def analytics_summary(repo: Repo):
    items = repo.incidents(public_only=True)

    def counts(field):
        result = {}
        for item in items:
            value = getattr(item, field)
            result[value] = result.get(value, 0) + 1
        return result

    return {
        "total_incidents": len(items),
        "filtered_noise_count": repo.filtered_noise_count(),
        "blocked_injections_count": repo.blocked_injections_count(),
        "self_resolved_faq_count": repo.self_resolved_faq_count(),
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


@router.get("/analytics/executive")
def executive_analytics(repo: Repo):
    return repo.executive_analytics()


@router.post("/analytics/ask")
def ask_analytics(payload: AnalyticsQuestion, repo: Repo, request: Request):
    if denied := _guard(request, repo, (payload.question,), "analytics_ask"):
        return denied
    with repo.analytics_snapshot() as path:
        return sql_agent.ask(path, payload.question)


@router.get("/benchmark/run")
def benchmark(request: Request) -> BenchmarkOut:
    data_dir = request.app.state.data_dir
    gold_path = data_dir / "benchmark_gold_v2.csv"
    if not gold_path.is_file():
        gold_path = data_dir / "benchmark_gold.csv"
    return pipeline.run_benchmark(gold_path, data_dir / "departments.csv")


def _csv_cell(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
        return "'" + value
    return value


@router.get("/export/incidents")
def export_incidents(repo: Repo, format: Literal["csv", "json"] = "csv"):
    items = [item.model_dump(mode="json") for item in repo.incidents(public_only=True)]
    headers = {"Content-Disposition": f'attachment; filename="incidents.{format}"'}
    if format == "json":
        return Response(json.dumps(items, ensure_ascii=False), media_type="application/json; charset=utf-8", headers=headers)
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(IncidentSummary.model_fields))
    writer.writeheader()
    for item in items:
        writer.writerow({field: _csv_cell(value) for field, value in item.items()})
    return Response(output.getvalue(), media_type="text/csv; charset=utf-8", headers=headers)
