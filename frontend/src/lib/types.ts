export type IntentType = "incident" | "faq" | "process_delay" | "suggestion";
export type PriorityLevel = "critical" | "high" | "medium" | "low";
export type IncidentStatus = "detected" | "routed" | "accepted" | "in_progress" | "verification" | "resolved" | "reopened";
export type ActorRole = "student" | "staff" | "executive" | "system";
export type PrivacyRole = Exclude<ActorRole, "system">;
export type StaffActionType = "confirm" | "split_appeal" | "merge_into" | "route" | "status_change" | "reopen" | "escalate";
export type LLMMode = "gemini" | "ollama" | "openai_compat" | "local_fallback";

export interface DepartmentIn {
  id: string;
  name: string;
  area: string;
  categories: string[];
  keywords: string[];
  escalation_contact: string | null;
  is_demo: boolean;
  responsibilities?: string;
  official_scope_summary?: string;
  related_units?: string;
  related_unit_ids?: string[];
  source_url?: string;
  source_urls?: string[];
  verification_note?: string;
  verified_at?: string;
  dataset_note?: string;
  is_conditional_route?: boolean;
}

export interface RagSource {
  doc_id: string;
  title: string;
  snippet: string;
  source_type: "regulation" | "past_incident" | "faq";
  score: number;
  source_url?: string;
  is_demo: boolean;
}

export interface DisputedAppeal {
  appeal_id: number;
  external_id: string;
  incident_id: number;
  incident_title: string;
  timestamp: string;
  text: string;
  disputed_reason: string | null;
  clarification_question: string | null;
}

export interface ClarificationRequest {
  clarification_text: string;
  source: "ucomplex_widget" | "staff_edit";
}

export interface ClarificationResponse {
  action_applied: "keep" | "split_to_new" | "update_hypothesis";
  explanation: string;
  updated_incident: IncidentDetail;
  created_incident: IncidentDetail | null;
  graph: EvidenceGraph;
}

export interface AppealPreviewRequest {
  text: string;
  building?: string;
  room?: string;
  author_role?: string;
}

export interface AppealIntakeRequest extends AppealPreviewRequest {
  channel?: string;
  is_anonymous?: boolean;
  source?: string;
  attachment_name?: string;
}

export interface IncidentMatch {
  id: number;
  title: string;
  appeal_count: number;
  status: IncidentStatus;
  building: string | null;
  room: string | null;
  recommended_department_id: string;
  recommended_department_name: string;
}

export interface AppealPreviewResult {
  clean_text: string;
  category: string;
  topic: string;
  intent_type: IntentType;
  building: string | null;
  room: string | null;
  is_safety_critical: boolean;
  recommended_department_id: string;
  recommended_department_name: string;
  rag_sources: RagSource[];
  matching_incident?: IncidentMatch | null;
}

export interface CampusPulseItem extends IncidentMatch {
  category: string;
  priority: PriorityLevel;
  is_recurring_wave: boolean;
  recurrence_label: string | null;
  updated_at: string;
  time_window_label?: string;
}

export interface IncidentJoinRequest {
  author_role?: string;
  channel?: string;
  comment?: string;
}

export interface AppealIntakeResult {
  external_id: string;
  appeal_id: number;
  incident_id: number;
  incident_title: string;
  category: string;
  priority: PriorityLevel;
  intent_type: IntentType;
  status: IncidentStatus;
  is_safety_critical: boolean;
  rag_sources: RagSource[];
}

export interface GraphNode {
  id: string;
  type: "appeal" | "appeal_cluster" | "location" | "service" | "incident" | "department" | "recurrence";
  label: string;
  subtitle: string | null;
  is_disputed: boolean;
  is_critical: boolean;
  hidden_count?: number;
  hidden_appeal_ids?: string[];
  position: Record<string, number>;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  label: string;
  is_disputed: boolean;
  animated: boolean;
}

export interface EvidenceGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface IncidentSummary {
  id: number;
  cluster_key: string;
  title: string;
  is_hypothesis: boolean;
  category: string;
  intent_type: IntentType;
  priority: PriorityLevel;
  status: IncidentStatus;
  is_safety_critical: boolean;
  is_sensitive_conflict: boolean;
  locked_by_human: boolean;
  confidence: number;
  needs_human_review: boolean;
  has_disputed_links: boolean;
  appeal_count: number;
  building: string | null;
  room: string | null;
  time_window_label: string;
  recommended_department_id: string;
  recommended_department_name: string;
  related_department_ids: string[];
  related_units_note: string;
  route_source_url: string;
  route_is_conditional: boolean;
  route_verification_note: string;
  recurrence_label: string | null;
  is_recurring_wave: boolean;
  reopen_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface AppealDetail {
  id: number;
  external_id: string;
  timestamp: string;
  text: string;
  redacted_text: string;
  pii_detected: string[];
  building: string | null;
  room: string | null;
  category: string;
  intent_type: IntentType;
  source: string;
  author_role: string;
  channel: string;
  data_origin: string;
  is_anonymous: boolean;
  link_reason: string | null;
  similarity_score: number | null;
  is_disputed: boolean;
  disputed_reason: string | null;
  clarification_question: string | null;
  clarification_answer: string | null;
}

export interface IncidentEventOut {
  id: number;
  incident_id: number;
  event_type: string;
  actor_role: ActorRole;
  note: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface IncidentDetail extends IncidentSummary {
  summary: string;
  grouping_rationale: string;
  recommended_action: string;
  appeals: AppealDetail[];
  rag_sources: RagSource[];
  graph: EvidenceGraph;
  events: IncidentEventOut[];
  role_notice: string | null;
}

export interface NotifyRequest {
  recipient?: string;
  note?: string;
}

export interface OutboxEmail {
  id: number;
  incident_id: number;
  incident_title: string;
  channel: "email";
  recipient: string;
  subject: string;
  body: string;
  status: "sent_smtp" | "outbox_demo" | "failed";
  error_message: string | null;
  trigger_type: "manual" | "route" | "escalate" | "sla_breach";
  created_at: string;
}

export interface SlaSimulation {
  incident: IncidentDetail;
  notification: OutboxEmail;
  sla_note: string;
}
export interface ImportCsvResponse {
  imported: number;
  skipped_duplicates: number;
  incidents_created: number;
  incidents_updated: number;
  pii_redacted_count: number;
  llm_mode: LLMMode;
  elapsed_ms: number;
}

export interface StaffActionRequest {
  action: StaffActionType;
  appeal_id?: number | null;
  target_incident_id?: number | null;
  department_id?: string | null;
  status?: IncidentStatus | null;
  actor_role: ActorRole;
  note?: string | null;
}

export interface ErrorEnvelope {
  error: {
    code: "VALIDATION_ERROR" | "NOT_FOUND" | "CONFLICT" | "LLM_FALLBACK" | "INTERNAL_ERROR";
    message: string;
    details: Record<string, unknown>;
  };
}

export interface AnalyticsSummary {
  total_incidents: number;
  total_appeals: number;
  grouped_incidents: number;
  safety_critical_incidents: number;
  disputed_incidents: number;
  by_category: Record<string, number>;
  by_priority: Partial<Record<PriorityLevel, number>>;
  by_status: Partial<Record<IncidentStatus, number>>;
  by_intent_type: Partial<Record<IntentType, number>>;
  by_department: Record<string, number>;
}

export interface IncidentFilters {
  category?: string;
  priority?: PriorityLevel;
  status?: IncidentStatus;
  intent_type?: IntentType;
  department_id?: string;
  only_groups?: boolean;
  search?: string;
}

export interface Health {
  status: "ok";
  llm_mode: LLMMode;
}

export interface LLMSettings {
  provider: LLMMode;
  configured_provider: LLMMode;
  base_url: string;
  model: string;
  has_api_key: boolean;
  privacy_mode: "local_only" | "pii_redacted_cloud";
}

interface AnalyticsCounts {
  incidents: number;
  appeals: number;
}

export interface ExecutiveAnalytics {
  totals: {
    total_appeals: number;
    total_incidents: number;
    grouped_incidents: number;
    safety_critical_incidents: number;
    disputed_incidents: number;
    reopened_incidents: number;
    recurring_waves: number;
    conditional_routes: number;
    confirmed_incidents: number;
    outbox_emails: number;
    sla_escalations: number;
  };
  by_category: (AnalyticsCounts & { category: string })[];
  by_department: (AnalyticsCounts & { department_id: string; department_name: string; critical: number })[];
  by_building: (AnalyticsCounts & { building: string; critical: number })[];
  by_intent: (AnalyticsCounts & { intent_type: IntentType })[];
  by_day: { day: string; appeals: number }[];
  by_channel: { channel: string; appeals: number }[];
  by_author_role: { author_role: string; appeals: number }[];
  top_rooms: (AnalyticsCounts & { building: string; room: string; recurring: number })[];
  recurring: {
    incident_id: number;
    title: string;
    category: string;
    priority: PriorityLevel;
    status: IncidentStatus;
    reopen_count: number;
    appeal_count: number;
  }[];
}

export interface AnalyticsAnswer {
  question: string;
  answer_summary: string;
  sql: string;
  columns: string[];
  rows: (string | number | null)[][];
  row_count: number;
  llm_mode: LLMMode;
}

export interface BenchmarkResult {
  dataset_size: number;
  expected_groups: number;
  predicted_groups: number;
  category_accuracy: number;
  pairwise_f1: number;
  pairwise_precision: number;
  pairwise_recall: number;
  routing_accuracy: number;
  safety_recall: number;
  time_saved_percent: number;
  estimated_manual_minutes: number;
  estimated_assisted_minutes: number;
  processing_seconds: number;
  false_merges: number;
  missed_links: number;
  llm_mode: LLMMode;
  hard_cases_summary: { case: string; passed: boolean }[];
}
