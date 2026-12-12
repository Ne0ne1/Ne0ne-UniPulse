const apiBase = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

export type AuthorRole = "student" | "teacher" | "staff";
export type IntentType = "incident" | "faq" | "process_delay" | "suggestion";
export type Priority = "critical" | "high" | "medium" | "low";
export type IncidentStatus = "detected" | "routed" | "accepted" | "in_progress" | "verification" | "resolved" | "reopened";

export type SecurityRefusal = {
  validation_decision: "reject_security";
  reason_code: "prompt_injection" | "text_too_long";
  user_message: string;
  example_hint?: null;
};

export type ValidationReply =
  | SecurityRefusal
  | { validation_decision: "reject_noise" | "reject_offtopic"; reason_code: string; user_message: string; example_hint: string }
  | { validation_decision: "needs_clarification"; clarification_question: string; next_clarification_step: 1 | 2 }
  | { validation_decision: "ready_to_confirm"; suggested_formulation: string; next_clarification_step: 1 | 2 };

interface PreviewInput {
  clarification_step?: 0 | 1 | 2;
  clarification_history?: string[];
  confirmed_formulation?: boolean;
  text: string;
  building?: string;
  room?: string;
  author_role: AuthorRole;
}

export interface IntakeInput extends PreviewInput {
  force_ticket?: boolean;
  is_anonymous: boolean;
  attachment_name?: string;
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

export interface AssistantAnswer {
  title: string;
  summary: string;
  steps: string[];
  sla_note: string | null;
  department_hint: string;
  sources: RagSource[];
  can_followup: boolean;
  llm_mode?: string;
  model?: string | null;
}

interface AssistantReply {
  validation_decision: "assistant_answer";
  assistant_answer: AssistantAnswer;
  ticket_recommended: boolean;
}

interface AssistantQuestion {
  question: string;
  topic_context?: string;
  history: { role: "user" | "assistant"; text: string }[];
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

export interface CampusPulseItem extends IncidentMatch {
  category: string;
  priority: Priority;
  is_recurring_wave: boolean;
  recurrence_label: string | null;
  updated_at: string;
  time_window_label?: string;
}

export interface AppealPreview {
  validation_decision: Exclude<ValidationReply["validation_decision"], "reject_security"> | "valid" | "needs_review";
  clarification_question?: string | null;
  suggested_formulation?: string | null;
  next_clarification_step: 0 | 1 | 2;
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
  matching_incident: IncidentMatch | null;
}

export interface AppealIntakeResult {
  assistant_answer?: AssistantAnswer | null;
  validation_decision: "valid" | "needs_review";
  needs_review: boolean;
  external_id: string;
  appeal_id: number;
  incident_id: number;
  incident_title: string;
  category: string;
  priority: Priority;
  intent_type: IntentType;
  status: IncidentStatus;
  is_safety_critical: boolean;
  rag_sources: RagSource[];
}

export type GraphNode = {
  id: string;
  type: "appeal" | "appeal_cluster" | "location" | "service" | "incident" | "department" | "recurrence";
  label: string;
  subtitle: string | null;
  is_disputed: boolean;
  is_critical: boolean;
  hidden_count: number;
  hidden_appeal_ids: string[];
  position: { x: number; y: number };
};

interface EvidenceGraph {
  nodes: GraphNode[];
  edges: { id: string; source: string; target: string; label: string; is_disputed: boolean; animated: boolean }[];
}

export interface StudentIncident extends IncidentMatch {
  category: string;
  priority: Priority;
  time_window_label?: string;
}

export interface GraphIncident extends StudentIncident {
  is_hypothesis: boolean;
  is_safety_critical: boolean;
  has_disputed_links: boolean;
  route_is_conditional: boolean;
  appeals: { id: number; external_id: string; redacted_text: string; is_disputed: boolean }[];
  graph: EvidenceGraph;
}

interface ClarificationPayload {
  action_applied: "keep" | "split_to_new" | "update_hypothesis";
  explanation: string;
  updated_incident: Pick<GraphIncident, "id" | "recommended_department_id" | "appeals">;
  created_incident: ClarificationPayload["updated_incident"] | null;
}

export interface ClarificationReceipt {
  action: ClarificationPayload["action_applied"];
  explanation: string;
  incidentId: number;
  departmentId: string;
  disputed: boolean;
}

export class RateLimitError extends Error {}

async function request<T>(path: string, signal?: AbortSignal, payload?: object): Promise<T> {
  const response = await fetch(`${apiBase}/api${path}`, {
    cache: "no-store",
    signal,
    ...(payload && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    if (response.status === 429) {
      throw new RateLimitError(typeof body?.detail === "string" ? body.detail : "Слишком много запросов. Подождите минуту и попробуйте снова.");
    }
    throw new Error(body?.error?.message ?? `Ошибка API (${response.status}).`);
  }
  return response.json();
}

export function mobileError(error: unknown) {
  return error instanceof Error && !(error instanceof TypeError)
    ? error.message
    : "Не удалось связаться с UniPulse. Проверьте подключение и повторите.";
}

export const mobileApi = {
  preview: (input: PreviewInput, signal: AbortSignal) =>
    request<AppealPreview | SecurityRefusal>("/appeals/preview", signal, input),
  pulse: (signal: AbortSignal) => request<CampusPulseItem[]>("/campus/pulse", signal),
  join: (id: number, author_role: AuthorRole, comment?: string) =>
    request<AppealIntakeResult>(`/incidents/${id}/join`, undefined, { author_role, channel: "mobile_form", comment }),
  chat: (input: AssistantQuestion) =>
    request<AssistantReply | Extract<ValidationReply, { user_message: string }>>("/assistant/chat", undefined, input),
  resolved: (topic: string, doc_id?: string) =>
    request<{ self_resolved_faq_count: number }>("/assistant/resolved", undefined, { topic, doc_id }),
  intake: (input: IntakeInput) =>
    request<AppealIntakeResult | ValidationReply | AssistantReply>("/appeals/intake", undefined, { ...input, channel: "mobile_form", source: "ucomplex_widget" }),
  async clarify(id: number, clarification_text: string): Promise<ClarificationReceipt> {
    const response = await request<ClarificationPayload>(`/appeals/${id}/clarify`, undefined, {
      clarification_text, source: "ucomplex_widget",
    });
    const target = response.created_incident ?? response.updated_incident;
    return {
      action: response.action_applied,
      explanation: response.explanation,
      incidentId: target.id,
      departmentId: target.recommended_department_id,
      disputed: target.appeals.some((appeal) => appeal.id === id && appeal.is_disputed),
    };
  },
  studentIncident: (id: number, signal: AbortSignal) =>
    request<StudentIncident>(`/incidents/${id}?role=student&follow_merge=true`, signal),
  graphIncident: (id: number, signal: AbortSignal) =>
    request<GraphIncident>(`/incidents/${id}?role=executive&follow_merge=true`, signal),
};
