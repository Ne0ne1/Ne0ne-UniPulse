"""Typed integration contracts shared across backend/core, backend/api, backend/db, and frontend."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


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


class AppealIn(BaseModel):
    external_id: str
    timestamp: str
    text: str
    building: Optional[str] = None
    room: Optional[str] = None
    source: str = "csv"
    is_anonymous: bool = False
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


class AppealPreviewOut(BaseModel):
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
    code: Literal["VALIDATION_ERROR", "NOT_FOUND", "CONFLICT", "LLM_FALLBACK", "INTERNAL_ERROR"]
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    error: ErrorDetail
