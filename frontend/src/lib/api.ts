import type {
  AnalyticsSummary,
  AnalyticsAnswer,
  AppealIntakeRequest,
  AppealIntakeResult,
  AppealPreviewRequest,
  AppealPreviewResult,
  BenchmarkResult,
  CampusPulseItem,
  ClarificationRequest,
  ClarificationResponse,
  DepartmentIn,
  DisputedAppeal,
  ErrorEnvelope,
  ExecutiveAnalytics,
  Health,
  ImportCsvResponse,
  IncidentDetail,
  IncidentFilters,
  IncidentJoinRequest,
  IncidentSummary,
  LLMMode,
  LLMSettings,
  NotifyRequest,
  OutboxEmail,
  PrivacyRole,
  RagSource,
  SlaSimulation,
  StaffActionRequest,
} from "./types";

const apiUrl = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

async function request(path: string, options?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${apiUrl}/api${path}`, { ...options, cache: "no-store" });
  } catch (error) {
    if (options?.signal?.aborted) throw error;
    throw new Error("Нет связи с API. Проверьте, запущен ли сервер.");
  }

  if (!response.ok) {
    const body: Partial<ErrorEnvelope> | null = await response.json().catch(() => null);
    const line = body?.error?.details?.line;
    const message = body?.error?.message ?? `Ошибка API (HTTP ${response.status}).`;
    throw new Error(typeof line === "number" ? `${message} Строка ${line}.` : message);
  }

  return response;
}

async function json<T>(path: string, options?: RequestInit): Promise<T> {
  return (await request(path, options)).json();
}

function post<T>(path: string, payload: object, signal?: AbortSignal): Promise<T> {
  return json<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
}

export type ImportSource = { demo: 5 | 350 | 500 } | { appeals: File; departments?: File };
export type IncidentAction = Omit<StaffActionRequest, "actor_role">;

export const api = {
  health: (signal?: AbortSignal) => json<Health>("/health", { signal }),
  departments: (signal?: AbortSignal) => json<DepartmentIn[]>("/departments", { signal }),
  summary: (signal?: AbortSignal) => json<AnalyticsSummary>("/analytics/summary", { signal }),
  executiveAnalytics: (signal?: AbortSignal) => json<ExecutiveAnalytics>("/analytics/executive", { signal }),
  askAnalytics: (question: string) => post<AnalyticsAnswer>("/analytics/ask", { question }),
  benchmark: (signal?: AbortSignal) => json<BenchmarkResult>("/benchmark/run", { signal }),
  llmSettings: (signal?: AbortSignal) => json<LLMSettings>("/settings/llm", { signal }),
  updateLlmSettings: (payload: { provider: LLMMode; api_key?: string }) =>
    post<LLMSettings>("/settings/llm", payload),
  disputed: (signal?: AbortSignal) => json<DisputedAppeal[]>("/appeals/disputed", { signal }),
  clarify: (id: number, payload: ClarificationRequest) =>
    post<ClarificationResponse>(`/appeals/${id}/clarify`, payload),
  suggest: (text: string, signal?: AbortSignal) =>
    json<RagSource[]>(`/kb/suggest?${new URLSearchParams({ q: text, limit: "2" })}`, { signal }),
  intake: (payload: AppealIntakeRequest) => post<AppealIntakeResult>("/appeals/intake", payload),
  preview: (payload: AppealPreviewRequest, signal?: AbortSignal) =>
    post<AppealPreviewResult>("/appeals/preview", payload, signal),
  campusPulse: (signal?: AbortSignal) => json<CampusPulseItem[]>("/campus/pulse", { signal }),
  joinIncident: (id: number, payload: IncidentJoinRequest = {}) =>
    post<AppealIntakeResult>(`/incidents/${id}/join`, payload),
  incidents(filters: IncidentFilters = {}, signal?: AbortSignal) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value) query.set(key, String(value));
    }
    const search = query.size ? `?${query}` : "";
    return json<IncidentSummary[]>(`/incidents${search}`, { signal });
  },
  incident: (id: number, role: PrivacyRole, signal?: AbortSignal) =>
    json<IncidentDetail>(`/incidents/${id}?role=${role}&follow_merge=true`, { signal }),
  notify: (id: number, payload: NotifyRequest) =>
    post<OutboxEmail>(`/incidents/${id}/notify`, payload),
  outbox: (signal?: AbortSignal) => json<OutboxEmail[]>("/notifications/outbox", { signal }),
  simulateSla: (id: number) => post<SlaSimulation>(`/incidents/${id}/sla/simulate`, {}),
  importCsv(source: ImportSource) {
    if ("demo" in source) {
      return json<ImportCsvResponse>(`/import/csv?use_demo=true&demo_set=${source.demo}`, { method: "POST" });
    }
    const body = new FormData();
    body.append("appeals_file", source.appeals);
    if (source.departments) body.append("departments_file", source.departments);
    return json<ImportCsvResponse>("/import/csv", { method: "POST", body });
  },
  reset: () => json<{ status: "ok" }>("/demo/reset", { method: "POST" }),
  action: (id: number, action: IncidentAction) =>
    post<IncidentDetail>(`/incidents/${id}/actions`, { ...action, actor_role: "staff" }),
  async exportIncidents(format: "csv" | "json") {
    const response = await request(`/export/incidents?format=${format}`);
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `incidents.${format}`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
};

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Не удалось выполнить операцию.";
}
