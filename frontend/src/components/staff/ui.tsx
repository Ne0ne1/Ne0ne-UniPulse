import { AlertCircle, ArrowLeft, ChevronRight, CircleCheck, ClipboardList, Clock3, FileText, ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";
import { statusLabels } from "@/lib/labels";
import type { CaseItem, Complexity, DeliveryStatus, StaffRole } from "@/lib/staff-api";

export const staffRoleLabels: Record<StaffRole, string> = {
  employee: "Сотрудник",
  director: "Директор института",
  vice_rector: "Проректор",
  rector: "Ректор",
};

export const complexityLabels: Record<Complexity | "unrated", string> = {
  low: "Низкая",
  medium: "Средняя",
  high: "Высокая",
  unrated: "Не оценена",
};

export const deliveryLabels: Record<DeliveryStatus, string> = {
  sent: "Письмо отправлено",
  queued_demo: "Письмо в очереди отправки",
  failed: "Ошибка отправки письма",
};

const dateFormat = new Intl.DateTimeFormat("ru-RU", { dateStyle: "long" });

export function staffDate(value: string) {
  const date = new Date(value.length === 10 ? `${value}T12:00:00` : value);
  return Number.isNaN(date.valueOf()) ? value : dateFormat.format(date);
}

export function displayContext(value: string) {
  return value.replace(/\b\d{4}-\d{2}-\d{2}\b/g, staffDate);
}

const decimal = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });

export function resolutionDuration(minutes: number | null) {
  if (minutes === null) return "—";
  if (minutes < 1) return "Менее 1 мин";
  if (minutes < 60) return `${Math.round(minutes)} мин`;
  if (minutes < 1440) return `${decimal.format(minutes / 60)} ч`;
  return `${decimal.format(minutes / 1440)} дн`;
}

export function resolutionPercent(value: number | null) {
  return value == null ? "—" : `${decimal.format(value)}%`;
}

export function Status({ item }: { item: CaseItem }) {
  const tone = item.status === "resolved" ? "done" : item.requires_clarification ? "warm" : "neutral";
  const label = item.status === "resolved" ? "Завершено" : item.requires_clarification ? "Ожидает уточнения" : statusLabels[item.status];
  return <span className="staff-tag" data-tone={tone}>{label}</span>;
}

export function Delivery({ status }: { status: DeliveryStatus | null }) {
  if (!status) return <span className="staff-muted">Письмо: статус не указан</span>;
  const Icon = status === "sent" ? CircleCheck : status === "queued_demo" ? Clock3 : AlertCircle;
  return (
    <span className="staff-delivery" data-tone={status === "sent" ? "done" : status === "failed" ? "danger" : "neutral"}>
      <Icon size={16} aria-hidden="true" /> {deliveryLabels[status]}
    </span>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="staff-empty"><ClipboardList size={19} aria-hidden="true" /><p>{children}</p></div>;
}

export function Feedback({ text, retry, calm = false }: { text: string; retry?: () => void; calm?: boolean }) {
  if (!text) return null;
  return (
    <div className="staff-feedback" data-calm={calm} role={calm ? "status" : "alert"}>
      <AlertCircle size={18} aria-hidden="true" /><span>{text}</span>
      {retry && <button className="staff-button staff-button--quiet" onClick={retry}>Повторить</button>}
    </div>
  );
}

export function Loading({ label = "Загружаем данные…" }: { label?: string }) {
  return <p className="staff-loading" role="status">{label}</p>;
}

export function Back({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return <button type="button" className="staff-back" onClick={onClick}><ArrowLeft size={17} aria-hidden="true" />{children}</button>;
}

export function CaseList({ items, onOpen, showHistory = false, extra }: {
  items: CaseItem[];
  onOpen: (id: number) => void;
  showHistory?: boolean;
  extra?: (item: CaseItem) => ReactNode;
}) {
  return (
    <ul className="staff-records">
      {items.map((item) => {
        const Icon = item.is_safety_critical ? ShieldAlert : FileText;
        return (
          <li key={item.id} className="staff-record">
            <div className="staff-row-icon" data-tone={item.is_safety_critical ? "danger" : "neutral"}>
              <Icon size={19} aria-hidden="true" />
            </div>
            <div className="staff-record-main">
              <button type="button" className="staff-record-title" onClick={() => onOpen(item.id)}>{item.title}</button>
              <p className="staff-record-context">{displayContext(item.location_or_service)}{item.assigned_to_name && ` · ${item.assigned_to_name}`}</p>
              {showHistory && item.resolution_summary && <p className="staff-history-summary">{item.resolution_summary}</p>}
              {showHistory && <p className="staff-record-context">{item.resolved_at && `${staffDate(item.resolved_at)} · `}<Delivery status={item.notification_status} /></p>}
              {extra?.(item)}
            </div>
            <div className="staff-record-end">
              <Status item={item} />
              <ChevronRight className="staff-record-chevron" size={17} aria-hidden="true" />
            </div>
          </li>
        );
      })}
    </ul>
  );
}
