"""Typed integration contracts shared across backend/core, backend/api, backend/db, and frontend."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Optional
from pydantic import BaseModel, Field, StringConstraints


IntentType = Literal["incident", "faq", "process_delay", "suggestion"]
PriorityLevel = Literal["critical", "high", "medium", "low"]
IncidentStatus = Literal[
    "detected",
    "routed",
    "accepted",
    "in_progress",
    "verification",
    "resolved",
    "reopened",
]
ActorRole = Literal["student", "staff", "executive", "system"]
AuthorRole = Literal["student", "teacher", "staff", "unknown"]
IntakeChannel = Literal["web_form", "mobile_form", "email", "staff_intake", "ucomplex_widget", "csv"]
StaffActionType = Literal[
    "confirm",
    "split_appeal",
    "merge_into",
    "route",
    "status_change",
    "reopen",
    "escalate",
]
LLMMode = Literal["gemini", "ollama", "openai_compat", "local_fallback"]


class DepartmentIn(BaseModel):
    id: str
    name: str
    area: str = ""
    categories: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    escalation_contact: Optional[str] = None
    is_demo: bool = True
    # Official v2 CHSU metadata (chesu.ru)
    responsibilities: str = ""
    official_scope_summary: str = ""
    related_units: str = ""
    related_unit_ids: list[str] = Field(default_factory=list)
    source_url: str = ""
    source_urls: list[str] = Field(default_factory=list)
    verification_note: str = ""
    verified_at: str = ""
    dataset_note: str = ""
    is_conditional_route: bool = False


ValidationDecision = Literal[
    "valid", "reject_noise", "reject_offtopic", "reject_security", "needs_clarification", "ready_to_confirm", "needs_review"
]


class SecurityGuards(BaseModel):
    prompt_injection: bool = True
    pii_pre_llm_shield: bool = True
    sql_readonly_sandbox: bool = True
    max_text_length: int
    rate_limit_per_min: int
    rate_limit_enabled: bool


class SecurityStatusOut(BaseModel):
    privacy_mode: str
    llm_provider: LLMMode
    fz152_compliant: bool = True
    blocked_injections_count: int
    filtered_noise_count: int
    rate_limited_count: int
    guards: SecurityGuards
    recent_security_events: list[dict[str, Any]]


class ClarificationContext(BaseModel):
    clarification_step: int = Field(default=0, ge=0, le=2)
    clarification_history: list[str] = Field(default_factory=list, max_length=2)
    confirmed_formulation: bool = False


class ValidationResult(BaseModel):
    validation_decision: ValidationDecision = "valid"
    reason_code: str = ""
    user_message: str | None = None
    example_hint: str | None = None
    clarification_question: str | None = None
    suggested_formulation: str | None = None
    next_clarification_step: int = 0
    needs_review: bool = False


class AppealIn(ClarificationContext):
    needs_review: bool = False
    external_id: str
    timestamp: str
    text: str
    building: Optional[str] = None
    room: Optional[str] = None
    source: str = "csv"
    is_anonymous: bool = False
    applicant_email: str | None = None
    author_role: str = "student"
    channel: str = "web_form"
    data_origin: str = "live_intake"


class NormalizedAppeal(BaseModel):
    external_id: str
    dedup_key: str
    timestamp: str
    timestamp_minutes: Optional[int] = None
    calendar_day: Optional[str] = None
    raw_text: str
    clean_core_text: str = ""
    redacted_text: str
    pii_detected: list[str] = Field(default_factory=list)
    building: Optional[str] = None
    room: Optional[str] = None
    floor: Optional[int] = None
    class_period: Optional[int] = None
    topic: str = "general"
    category: str
    intent_type: IntentType
    service_tags: list[str] = Field(default_factory=list)
    is_safety_critical: bool = False
    is_sensitive_conflict: bool = False
    missing_fields: list[str] = Field(default_factory=list)
    author_role: str = "student"
    channel: str = "web_form"
    data_origin: str = "live_intake"


class AppealLink(BaseModel):
    external_id: str
    link_reason: str
    similarity_score: float = Field(ge=0.0, le=1.0)
    is_disputed: bool = False
    disputed_reason: Optional[str] = None
    clarification_question: Optional[str] = None


class RagSource(BaseModel):
    doc_id: str
    title: str
    snippet: str
    source_type: Literal["regulation", "past_incident", "faq"]
    score: float = Field(ge=0.0, le=1.0)
    source_url: str = ""
    is_demo: bool = True


class AssistantAnswer(BaseModel):
    title: str
    summary: str
    steps: list[str] = Field(min_length=1, max_length=3)
    sla_note: str | None = None
    department_hint: str
    sources: list[RagSource]
    can_followup: bool = True
    llm_mode: LLMMode = "local_fallback"
    model: str | None = None


class AssistantMessage(BaseModel):
    role: Literal["user", "student", "assistant"]
    text: str


class AssistantChatRequest(BaseModel):
    question: str
    topic_context: str | None = None
    history: list[AssistantMessage] = Field(default_factory=list)


class AssistantChatResponse(BaseModel):
    validation_decision: Literal["assistant_answer"] = "assistant_answer"
    assistant_answer: AssistantAnswer
    ticket_recommended: bool = False


class AssistantResolution(BaseModel):
    topic: str | None = None
    doc_id: str | None = None


class GraphNode(BaseModel):
    id: str
    type: Literal["appeal", "appeal_cluster", "location", "service", "incident", "department", "recurrence"]
    label: str
    subtitle: Optional[str] = None
    is_disputed: bool = False
    is_critical: bool = False
    hidden_count: int = 0
    hidden_appeal_ids: list[str] = Field(default_factory=list)
    position: dict[str, float] = Field(default_factory=lambda: {"x": 0.0, "y": 0.0})


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    label: str
    is_disputed: bool = False
    animated: bool = False


class EvidenceGraph(BaseModel):
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)


class IncidentDraft(BaseModel):
    cluster_key: str
    title: str
    is_hypothesis: bool = True
    topic: str = "general"
    category: str
    intent_type: IntentType
    priority: PriorityLevel
    is_safety_critical: bool = False
    is_sensitive_conflict: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    needs_human_review: bool = False
    building: Optional[str] = None
    room: Optional[str] = None
    time_window_label: str
    summary: str
    grouping_rationale: str
    recommended_department_id: str
    recommended_department_name: str
    related_department_ids: list[str] = Field(default_factory=list)
    related_units_note: str = ""
    route_source_url: str = ""
    route_is_conditional: bool = False
    route_verification_note: str = ""
    recurrence_of_cluster_key: Optional[str] = None
    recurrence_label: Optional[str] = None
    is_recurring_wave: bool = False
    recommended_action: str
    rag_sources: list[RagSource] = Field(default_factory=list)
    links: list[AppealLink] = Field(default_factory=list)
    graph: EvidenceGraph = Field(default_factory=EvidenceGraph)


class IncidentSummary(BaseModel):
    id: int
    cluster_key: str
    title: str
    is_hypothesis: bool = True
    category: str
    intent_type: IntentType
    priority: PriorityLevel
    status: IncidentStatus = "detected"
    is_safety_critical: bool = False
    is_sensitive_conflict: bool = False
    locked_by_human: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    needs_human_review: bool = False
    has_disputed_links: bool = False
    appeal_count: int = 1
    building: Optional[str] = None
    room: Optional[str] = None
    time_window_label: str = ""
    recommended_department_id: str
    recommended_department_name: str
    related_department_ids: list[str] = Field(default_factory=list)
    related_units_note: str = ""
    route_source_url: str = ""
    route_is_conditional: bool = False
    route_verification_note: str = ""
    recurrence_label: Optional[str] = None
    is_recurring_wave: bool = False
    reopen_count: int = 0
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class AppealDetail(BaseModel):
    needs_review: bool = False
    id: int
    external_id: str
    timestamp: str
    text: str
    redacted_text: str
    pii_detected: list[str] = Field(default_factory=list)
    building: Optional[str] = None
    room: Optional[str] = None
    category: str
    intent_type: IntentType
    source: str = "csv"
    author_role: str = "student"
    channel: str = "web_form"
    data_origin: str = "live_intake"
    is_anonymous: bool = False
    link_reason: Optional[str] = None
    similarity_score: Optional[float] = None
    is_disputed: bool = False
    disputed_reason: Optional[str] = None
    clarification_question: Optional[str] = None
    clarification_answer: Optional[str] = None


class IncidentEventOut(BaseModel):
    id: int
    incident_id: int
    event_type: str
    actor_role: ActorRole
    note: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class IncidentDetail(IncidentSummary):
    summary: str
    grouping_rationale: str
    recommended_action: str
    appeals: list[AppealDetail] = Field(default_factory=list)
    rag_sources: list[RagSource] = Field(default_factory=list)
    graph: EvidenceGraph = Field(default_factory=EvidenceGraph)
    events: list[IncidentEventOut] = Field(default_factory=list)
    role_notice: Optional[str] = None


class BatchAnalysisOut(BaseModel):
    normalized_appeals: list[NormalizedAppeal]
    incidents: list[IncidentDraft]
    llm_mode: LLMMode
    pii_redacted_count: int = 0
    elapsed_ms: int = 0


class ImportCsvResponse(BaseModel):
    imported: int
    skipped_duplicates: int
    incidents_created: int
    incidents_updated: int
    pii_redacted_count: int
    llm_mode: LLMMode
    elapsed_ms: int


class StaffActionRequest(BaseModel):
    action: StaffActionType
    appeal_id: Optional[int] = None
    target_incident_id: Optional[int] = None
    department_id: Optional[str] = None
    status: Optional[IncidentStatus] = None
    actor_role: ActorRole = "staff"
    note: Optional[str] = None


class ClarificationRequest(BaseModel):
    clarification_text: str = Field(min_length=2)
    source: Literal["ucomplex_widget", "staff_edit"] = "ucomplex_widget"


class ClarificationOut(BaseModel):
    action_suggested: Literal["keep", "split_to_new", "update_hypothesis"]
    explanation: str
    updated_link_reason: str
    is_disputed: bool = False
    updated_incident_title: Optional[str] = None
    updated_grouping_rationale: Optional[str] = None
    new_incident_draft: Optional[IncidentDraft] = None


class ClarificationResponse(BaseModel):
    action_applied: Literal["keep", "split_to_new", "update_hypothesis"]
    explanation: str
    updated_incident: IncidentDetail
    created_incident: Optional[IncidentDetail] = None
    graph: EvidenceGraph


class BenchmarkOut(BaseModel):
    dataset_size: int
    expected_groups: int
    predicted_groups: int
    category_accuracy: float
    pairwise_precision: float
    pairwise_recall: float
    pairwise_f1: float
    false_merges: int
    missed_links: int
    routing_accuracy: float
    safety_recall: float
    processing_seconds: float
    estimated_manual_minutes: float
    estimated_assisted_minutes: float
    time_saved_percent: float
    llm_mode: LLMMode
    hard_cases_summary: list[dict[str, Any]] = Field(default_factory=list)


class AppealPreviewOut(ValidationResult):
    clean_text: str
    category: str
    topic: str
    intent_type: IntentType
    building: Optional[str] = None
    room: Optional[str] = None
    is_safety_critical: bool = False
    recommended_department_id: str = ""
    recommended_department_name: str = ""
    rag_sources: list[RagSource] = Field(default_factory=list)


class ErrorDetail(BaseModel):
    code: Literal[
        "VALIDATION_ERROR", "UNAUTHORIZED", "FORBIDDEN", "NOT_FOUND", "CONFLICT", "LLM_FALLBACK", "INTERNAL_ERROR"
    ]
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


StaffRole = Literal["employee", "director", "vice_rector", "rector"]
ExecutiveRole = Literal["director", "vice_rector", "rector"]
StaffDirection = Literal["infrastructure", "finance"]
StaffComplexity = Literal["low", "medium", "high"]
StaffPeriod = Literal["7d", "30d", "all"]
StaffCaseFilter = Literal["incoming", "completed", "open", "high", "medium", "low", "unrated"]
StaffDeliveryStatus = Literal["sent", "queued_demo", "failed"]
StaffText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class StaffDepartment(BaseModel):
    id: str
    name: str


class StaffLoginRequest(BaseModel):
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    role: StaffRole
    department_id: str | None = None
    email: str | None = Field(default=None, max_length=254)
    direction: StaffDirection | None = None
    building_scope: str | None = None


class StaffProfile(BaseModel):
    user_id: str
    full_name: str
    email: str | None
    role: StaffRole
    department_id: str | None
    scope_department_ids: list[str]
    direction: StaffDirection | None = None
    building_scope: str | None = None

    def can_read_inbox_case(self, owner_role: ExecutiveRole, department_id: str) -> bool:
        return self.role == "rector" or (
            self.role == owner_role
            and (self.role == "director" or department_id in self.scope_department_ids)
        )


class StaffSessionOut(BaseModel):
    token: str
    profile: StaffProfile
    is_demo_session: Literal[True] = True


class StaffScopeOption(BaseModel):
    description: str
    scope_department_ids: list[str]


class StaffDirectionOption(StaffScopeOption):
    id: StaffDirection
    name: str


class StaffRoleOption(StaffScopeOption):
    role: ExecutiveRole
    name: str
    directions: list[StaffDirectionOption] = Field(default_factory=list)
    default_direction: StaffDirection | None = None


class StaffDemoPreset(StaffLoginRequest):
    is_demo: Literal[True] = True


class StaffAuthOptions(BaseModel):
    departments: list[StaffDepartment]
    executive_roles: list[StaffRoleOption]
    demo_presets: list[StaffDemoPreset]
    is_demo: Literal[True] = True


class StaffCaseItem(BaseModel):
    id: int
    title: str
    category: str
    status: IncidentStatus
    department_id: str
    location_or_service: str
    priority: PriorityLevel
    priority_label: str
    priority_rationale: str
    appeal_count: int
    is_safety_critical: bool
    is_possible_recurrence: bool
    is_recurring_wave: bool = False
    previous_incident_id: int | None
    created_at: str
    assigned_to_id: str | None
    assigned_to_name: str | None
    claimed_at: str | None
    claim_expires_at: str | None = None
    claim_ttl_minutes: int | None = None
    complexity_level: StaffComplexity | None
    resolved_at: str | None
    resolution_summary: str | None
    notification_status: StaffDeliveryStatus | None = None
    requires_clarification: bool = False


class StaffQueueSummary(BaseModel):
    period_label: str
    total_appeals_merged: int
    faq_self_resolved: int
    noise_filtered: int
    text: str


class StaffQueue(BaseModel):
    department: StaffDepartment
    building_scope: str | None = None
    available: list[StaffCaseItem]
    in_progress: list[StaffCaseItem]
    ai_summary: StaffQueueSummary


class StaffCaseAppeal(BaseModel):
    id: int
    external_id: str | None = None
    text: str
    timestamp: str
    is_anonymous: bool
    author_role: str | None


class StaffHelpRequest(BaseModel):
    target_department_id: str | None = None
    note: StaffText


class StaffHelpOut(StaffHelpRequest):
    target_department_id: str
    target_department_name: str | None = None
    id: int
    incident_id: int
    requested_by_id: str
    requested_by_name: str
    status: Literal["open", "closed"]
    created_at: str


class StaffCaseHints(BaseModel):
    what_to_do: list[str]
    how_to_verify: str
    cause_hypothesis: str | None = None
    is_hypothesis: bool = False


class StaffRecurrenceInfo(BaseModel):
    previous_incident_id: int
    previous_resolution_summary: str | None
    previous_verification_note: str | None
    previous_owner_name: str | None
    elapsed_label: str | None


class StaffCaseDetail(StaffCaseItem):
    summary: str
    context_kind: Literal["field", "administrative"]
    building: str | None
    room: str | None
    request_date: str
    appeals: list[StaffCaseAppeal]
    help_requests: list[StaffHelpOut]
    hints: StaffCaseHints
    recurrence_info: StaffRecurrenceInfo | None
    is_sensitive_conflict: bool
    executive_owner_role: ExecutiveRole | None
    clarification_note: str | None
    merge_rationale: str | None = None
    is_hypothesis: bool = False


class StaffCompleteRequest(BaseModel):
    resolution_summary: StaffText
    complexity_level: StaffComplexity | None = None
    idempotency_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None


class DraftReplyRequest(BaseModel):
    staff_notes: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class DraftReplyOut(BaseModel):
    draft: str
    llm_mode: LLMMode
    model: str | None = None


class CaseAskAiRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=2000)]


class CaseAskAiOut(BaseModel):
    answer: str
    llm_mode: Literal["ollama", "local_fallback"]
    model: str | None = None
    appeal_count: int


class StaffPostCloseQuestion(BaseModel):
    id: str
    question: str


class StaffPostCloseAnswer(BaseModel):
    question_id: str
    question: StaffText
    answer: StaffText


class StaffPostCloseRequest(BaseModel):
    answers: list[StaffPostCloseAnswer] = Field(default_factory=list, max_length=2)


class StaffPostCloseOut(BaseModel):
    saved_count: int


class StaffNotification(BaseModel):
    id: int
    status: StaffDeliveryStatus


class StaffCompleteOut(BaseModel):
    case: StaffCaseDetail
    already_completed: bool
    notification: StaffNotification | None
    post_close_questions: list[StaffPostCloseQuestion]


class StaffClarificationRequest(BaseModel):
    note: StaffText


class StaffClarificationOut(BaseModel):
    case: StaffCaseDetail
    notification: StaffNotification


class StaffRecurrenceNotice(BaseModel):
    incident_id: int
    previous_incident_id: int
    text: str


class StaffPersonalStats(BaseModel):
    completed_count: int
    completed_hard_count: int
    average_resolution_minutes: float | None
    no_recurrence_rate: float | None


class StaffMyCases(BaseModel):
    active: list[StaffCaseItem]
    help_requests: list[StaffHelpOut]
    completed: list[StaffCaseItem]
    recurrence_notices: list[StaffRecurrenceNotice]
    personal_stats: StaffPersonalStats


class StaffTeamComplexity(BaseModel):
    high: int = 0
    medium: int = 0
    low: int = 0
    unrated: int = 0


class StaffTeamEmployee(StaffPersonalStats):
    employee_id: str
    name: str
    department_id: str
    critical_completed_count: int
    active_count: int
    case_ids: list[int]


class StaffTeamHighlight(BaseModel):
    employee_name: str
    count: int
    case_ids: list[int]


class StaffFastestEmployee(BaseModel):
    employee_name: str
    average_resolution_minutes: float
    count: int


class StaffTeamProblem(BaseModel):
    category: str
    open_count: int


class StaffTeamUnit(BaseModel):
    id: str
    name: str
    incoming_count: int
    completed_count: int
    open_count: int
    average_resolution_minutes: float | None
    resolution_rate: float | None
    no_recurrence_rate: float | None
    by_complexity: StaffTeamComplexity
    fastest_employee: StaffFastestEmployee | None
    problems: list[StaffTeamProblem]
    employees: list[StaffTeamEmployee] = Field(default_factory=list)


class StaffTeamOverview(BaseModel):
    hierarchy_level: Literal["institutes", "directions", "departments"]
    units: list[StaffTeamUnit]
    period: StaffPeriod
    incoming_count: int
    completed_count: int
    open_count: int
    average_resolution_minutes: float | None = None
    resolution_rate: float | None = None
    no_recurrence_rate: float | None
    by_complexity: StaffTeamComplexity
    by_employee: list[StaffTeamEmployee]
    most_completed: StaffTeamHighlight | None
    most_completed_hard: StaffTeamHighlight | None
    fastest_employee: StaffFastestEmployee | None
