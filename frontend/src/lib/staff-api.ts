import type { IncidentStatus, PriorityLevel } from "./types";

export type ExecutiveRole = "director" | "vice_rector" | "rector";
export type StaffRole = ExecutiveRole | "employee";
export type StaffDirection = "infrastructure" | "finance";
export type Complexity = "low" | "medium" | "high";
export type Period = "7d" | "30d" | "all";
export type CaseFilter = "incoming" | "completed" | "open" | Complexity | "unrated";
export type DeliveryStatus = "sent" | "queued_demo" | "failed";

export interface StaffDepartment {
  id: string;
  name: string;
}

export interface LoginInput {
  full_name: string;
  role: StaffRole;
  department_id?: string | null;
  email?: string | null;
  direction?: StaffDirection | null;
  building_scope?: string | null;
}

export interface StaffProfile extends LoginInput {
  user_id: string;
  department_id: string | null;
  email: string | null;
  direction: StaffDirection | null;
  building_scope: string | null;
  scope_department_ids: string[];
}

interface StaffScopeOption {
  name: string;
  description: string;
  scope_department_ids: string[];
}

export interface StaffOptions {
  departments: StaffDepartment[];
  executive_roles: (StaffScopeOption & {
    role: ExecutiveRole;
    directions: (StaffScopeOption & { id: StaffDirection })[];
    default_direction: StaffDirection | null;
  })[];
  demo_presets: (LoginInput & { is_demo: true })[];
  is_demo: true;
}

export interface StaffSession {
  token: string;
  profile: StaffProfile;
  is_demo_session: true;
}

export interface CaseItem {
  id: number;
  title: string;
  category: string;
  status: IncidentStatus;
  department_id: string;
  location_or_service: string;
  priority: PriorityLevel;
  priority_label: string;
  priority_rationale: string;
  appeal_count: number;
  is_safety_critical: boolean;
  is_possible_recurrence: boolean;
  is_recurring_wave: boolean;
  previous_incident_id: number | null;
  created_at: string;
  assigned_to_id: string | null;
  assigned_to_name: string | null;
  claimed_at: string | null;
  claim_expires_at: string | null;
  claim_ttl_minutes: number | null;
  complexity_level: Complexity | null;
  resolved_at: string | null;
  resolution_summary: string | null;
  notification_status: DeliveryStatus | null;
  requires_clarification: boolean;
}

export interface DepartmentQueueData {
  department: StaffDepartment;
  building_scope: string | null;
  available: CaseItem[];
  in_progress: CaseItem[];
  ai_summary: {
    period_label: string;
    total_appeals_merged: number;
    faq_self_resolved: number;
    noise_filtered: number;
    text: string;
  };
}

export interface HelpInput {
  target_department_id?: string;
  note: string;
}

export interface HelpRequest extends HelpInput {
  target_department_id: string;
  target_department_name: string | null;
  id: number;
  incident_id: number;
  requested_by_id: string;
  requested_by_name: string;
  status: "open" | "closed";
  created_at: string;
}

export interface CaseDetail extends CaseItem {
  summary: string;
  context_kind: "field" | "administrative";
  building: string | null;
  room: string | null;
  request_date: string;
  appeals: { id: number; external_id?: string | null; text: string; timestamp: string; is_anonymous: boolean; author_role: string | null }[];
  help_requests: HelpRequest[];
  hints: { what_to_do: string[]; how_to_verify: string; cause_hypothesis: string | null; is_hypothesis: boolean };
  recurrence_info: {
    previous_incident_id: number;
    previous_resolution_summary: string | null;
    previous_verification_note: string | null;
    previous_owner_name: string | null;
    elapsed_label: string | null;
  } | null;
  is_sensitive_conflict: boolean;
  executive_owner_role: ExecutiveRole | null;
  clarification_note: string | null;
  merge_rationale?: string | null;
  is_hypothesis?: boolean;
}

export interface CompleteInput {
  resolution_summary: string;
  complexity_level?: Complexity | null;
  idempotency_key: string;
}

export interface DraftReply {
  draft: string;
  llm_mode: "ollama" | "local_fallback";
  model: string | null;
}

export interface CaseAiReply {
  answer: string;
  llm_mode: "ollama" | "local_fallback";
  model: string | null;
  appeal_count: number;
}

interface Notification {
  id: number;
  status: DeliveryStatus;
}

export interface Completion {
  case: CaseDetail;
  already_completed: boolean;
  notification: Notification | null;
  post_close_questions: { id: string; question: string }[];
}

export interface PostCloseAnswer {
  question_id: string;
  question: string;
  answer: string;
}

export interface MyCasesData {
  active: CaseItem[];
  help_requests: HelpRequest[];
  completed: CaseItem[];
  recurrence_notices: { incident_id: number; previous_incident_id: number; text: string }[];
  personal_stats: PersonalStats;
}

export interface PersonalStats {
  completed_count: number;
  completed_hard_count: number;
  average_resolution_minutes: number | null;
  no_recurrence_rate: number | null;
}

export interface EmployeeContribution extends PersonalStats {
  employee_id: string;
  name: string;
  department_id: string;
  active_count: number;
  critical_completed_count: number;
  case_ids: number[];
}

export interface TeamHighlight {
  employee_name: string;
  count: number;
  case_ids: number[];
}

export interface TeamOverview extends TeamMetrics {
  hierarchy_level: "institutes" | "directions" | "departments";
  units: TeamUnit[];
  period: Period;
  by_employee: EmployeeContribution[];
  most_completed: TeamHighlight | null;
  most_completed_hard: TeamHighlight | null;
}

export interface TeamMetrics {
  incoming_count: number;
  completed_count: number;
  open_count: number;
  average_resolution_minutes: number | null;
  resolution_rate: number | null;
  no_recurrence_rate: number | null;
  by_complexity: Record<Complexity | "unrated", number>;
  fastest_employee: { employee_name: string; average_resolution_minutes: number; count: number } | null;
}

export interface TeamUnit extends TeamMetrics {
  id: string;
  name: string;
  problems: { category: string; open_count: number }[];
  employees: TeamOverview["by_employee"];
}

export interface CaseQuery {
  period: Period;
  filter?: CaseFilter;
  ids?: number[];
  unit_id?: string;
  category?: string;
}

const base = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

interface StaffErrorBody {
  detail?: string;
  assigned_to_name?: string;
  error?: { message?: string; details?: { assigned_to_name?: string } };
}

export class StaffApiError extends Error {
  constructor(public readonly status: number, message: string, public readonly assignee?: string) {
    super(message);
    this.name = "StaffApiError";
  }
}

async function request<T>(path: string, options: {
  token?: string;
  data?: object;
  method?: "GET" | "POST";
  signal?: AbortSignal;
} = {}): Promise<T> {
  const headers = new Headers();
  if (options.token) headers.set("X-Staff-Session", options.token);
  if (options.data) headers.set("Content-Type", "application/json");

  let response: Response;
  try {
    response = await fetch(`${base}/api/staff${path}`, {
      headers,
      method: options.method ?? "GET",
      body: options.data ? JSON.stringify(options.data) : undefined,
      signal: options.signal,
      cache: "no-store",
    });
  } catch (failure) {
    if (options.signal?.aborted) throw failure;
    throw new StaffApiError(0, "Нет связи с сервером UniPulse. Проверьте подключение и повторите.");
  }
  if (response.ok) return response.json() as Promise<T>;

  const payload = await response.json().catch(() => null) as StaffErrorBody | null;
  const assignee = payload?.assigned_to_name ?? payload?.error?.details?.assigned_to_name;
  const messages: Record<number, string> = {
    401: "Демо-сессия закончилась. Войдите снова.",
    403: "Это действие или дело недоступно для вашего профиля.",
    404: "Дело не найдено или больше недоступно.",
    409: "Состояние дела изменилось. Обновили данные.",
  };
  const message = response.status === 409 && assignee
    ? `Дело уже взял коллега: ${assignee}.`
    : messages[response.status] ?? payload?.error?.message ?? payload?.detail ?? "Не удалось выполнить запрос.";
  throw new StaffApiError(response.status, message, assignee);
}

export const staffAuth = {
  options: (signal?: AbortSignal) => request<StaffOptions>("/auth/options", { signal }),
  login: (data: LoginInput) => request<StaffSession>("/auth/login", { method: "POST", data }),
  me: (token: string, signal?: AbortSignal) => request<StaffProfile>("/auth/me", { token, signal }),
  logout: (token: string) => request<{ status: "ok" }>("/auth/logout", { token, method: "POST" }),
};

export function staffClient(token: string, onUnauthorized: () => void) {
  async function send<T>(path: string, options?: { data?: object; method?: "POST"; signal?: AbortSignal }) {
    try {
      return await request<T>(path, { token, ...options });
    } catch (failure) {
      if (failure instanceof StaffApiError && failure.status === 401) onUnauthorized();
      throw failure;
    }
  }

  return {
    me: (signal?: AbortSignal) => send<StaffProfile>("/auth/me", { signal }),
    queue: (signal?: AbortSignal) => send<DepartmentQueueData>("/queue", { signal }),
    myCases: (signal?: AbortSignal) => send<MyCasesData>("/my-cases", { signal }),
    case: (id: number, signal?: AbortSignal) => send<CaseDetail>(`/cases/${id}`, { signal }),
    claim: (id: number) => send<CaseDetail>(`/cases/${id}/claim`, { method: "POST" }),
    releaseCase: (id: number) => send<CaseDetail>(`/cases/${id}/release`, { method: "POST" }),
    draftReply: (id: number, staff_notes: string) =>
      send<DraftReply>(`/cases/${id}/draft-reply`, { method: "POST", data: { staff_notes } }),
    requestHelp: (id: number, data: HelpInput) => send<HelpRequest>(`/cases/${id}/help`, { method: "POST", data }),
    askCaseAi: (id: number, question: string) =>
      send<CaseAiReply>(`/cases/${id}/ask-ai`, { method: "POST", data: { question } }),
    complete: (id: number, data: CompleteInput) => send<Completion>(`/cases/${id}/complete`, { method: "POST", data }),
    postClose: (id: number, answers: PostCloseAnswer[]) =>
      send<{ saved_count: number }>(`/cases/${id}/post-close`, { method: "POST", data: { answers } }),
    clarification: (id: number, note: string) => send<{ case: CaseDetail; notification: Notification }>(
      `/cases/${id}/request-clarification`, { method: "POST", data: { note } },
    ),
    team: (period: Period, signal?: AbortSignal) =>
      send<TeamOverview>(`/executive/team?period=${period}`, { signal }),
    inbox: (signal?: AbortSignal) => send<CaseItem[]>("/executive/inbox", { signal }),
    executiveCases: ({ period, ids, filter, unit_id, category }: CaseQuery, signal?: AbortSignal) => {
      const query = new URLSearchParams({ period });
      if (filter) query.set("filter", filter);
      if (unit_id) query.set("unit_id", unit_id);
      if (category) query.set("category", category);
      if (!ids?.length) return send<CaseItem[]>(`/executive/cases?${query}`, { signal });
      const requests = [];
      for (let offset = 0; offset < ids.length; offset += 500) {
        query.set("ids", ids.slice(offset, offset + 500).join(","));
        requests.push(send<CaseItem[]>(`/executive/cases?${query}`, { signal }));
      }
      return Promise.all(requests).then((batches) => batches.flat());
    },
  };
}

export type StaffClient = ReturnType<typeof staffClient>;

const liveEventNames = ["queue_updated", "case_claimed", "case_completed", "help_requested", "recurrence_detected"];

export function openStaffStream(token: string, handlers: {
  open: () => void;
  error: () => void;
  update: () => void;
}) {
  const query = new URLSearchParams({ staff_session: token });
  const stream = new EventSource(`${base}/api/staff/stream?${query}`);
  stream.onopen = handlers.open;
  stream.onerror = handlers.error;
  for (const event of liveEventNames) stream.addEventListener(event, handlers.update);
  return () => stream.close();
}

export function staffError(failure: unknown) {
  return failure instanceof Error ? failure.message : "Не удалось выполнить запрос.";
}
