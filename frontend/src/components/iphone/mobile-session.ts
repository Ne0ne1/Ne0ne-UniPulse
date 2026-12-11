import { useMemo, useSyncExternalStore } from "react";
import type { AppealIntakeResult, GraphIncident, StudentIncident } from "./mobile-api";

export type TrackedAppeal = Pick<AppealIntakeResult, "appeal_id" | "external_id" | "incident_id" | "incident_title" | "status" | "priority"> & {
  department?: string;
  joined?: boolean;
};

const key = "unipulse-mobile-appeals-v2";
const empty = "[]";
let memory: string | undefined;

function snapshot() {
  if (memory !== undefined) return memory;
  try {
    return window.sessionStorage.getItem(key) ?? empty;
  } catch {
    return empty;
  }
}

function read(value: string): TrackedAppeal[] {
  try {
    const parsed: unknown = JSON.parse(value);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function subscribe(callback: () => void) {
  window.addEventListener(key, callback);
  return () => window.removeEventListener(key, callback);
}

export function useTrackedAppeals() {
  const serialized = useSyncExternalStore(subscribe, snapshot, () => empty);
  return useMemo(() => read(serialized), [serialized]);
}

function save(items: TrackedAppeal[]) {
  const serialized = JSON.stringify(items);
  if (serialized === snapshot()) return;
  memory = serialized;
  try {
    window.sessionStorage.setItem(key, serialized);
  } catch {
    // Keep tracking available in this tab when storage is disabled.
  }
  window.dispatchEvent(new Event(key));
}

export function trackAppeal(result: AppealIntakeResult, joined: boolean) {
  const { appeal_id, external_id, incident_id, category, status, priority } = result;
  const items = read(snapshot()).filter((item) => item.external_id !== external_id);
  const title = category && category !== "Конфликт интересов" ? category : "Обращение";
  save([{ appeal_id, external_id, incident_id, incident_title: title, status, priority, joined }, ...items]);
}

export function updateTrackedAppeals(detail: StudentIncident, requestedId: number): void;
export function updateTrackedAppeals(detail: GraphIncident): void;
export function updateTrackedAppeals(detail: StudentIncident | GraphIncident, requestedId?: number) {
  if (requestedId === undefined && "appeals" in detail) {
    // Executive membership can reassign a tracked appeal after a split.
    // Only the student response supplies the phone's displayed metadata.
    const members = new Set(detail.appeals.map((appeal) => appeal.external_id));
    if (!members.size) return;
    save(read(snapshot()).map((item) => members.has(item.external_id) ? { ...item, incident_id: detail.id } : item));
    return;
  }
  const title = detail.title.trim();
  save(read(snapshot()).map((item) => item.incident_id === requestedId ? {
    ...item,
    incident_id: detail.id,
    incident_title: title && title !== "Обращение" ? title : item.incident_title || "Обращение",
    status: detail.status,
    priority: detail.priority,
    department: detail.recommended_department_name || undefined,
  } : item));
}

export function moveTrackedAppeal(appealId: number, incidentId: number) {
  save(read(snapshot()).map((item) => item.appeal_id === appealId && item.incident_id !== incidentId
    ? { ...item, incident_id: incidentId, department: undefined }
    : item));
}
