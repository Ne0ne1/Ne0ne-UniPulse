import { Search } from "lucide-react";
import { useState } from "react";
import type { CaseItem, DepartmentQueueData } from "@/lib/staff-api";
import { ActiveClaim } from "./claim-controls";
import { CaseList, displayContext, Empty, Feedback } from "./ui";
import { useClaimExpiration } from "./workspace-state";

export type SyncState = "connecting" | "live" | "polling";

interface QueueProps {
  queue: DepartmentQueueData;
  sync: SyncState;
  conflict?: string;
  pendingClaim: number | null;
  userId: string;
  releasing: boolean;
  onOpen: (id: number) => void;
  onClaim: (id: number) => void;
  onRelease: (id: number) => void;
  onExpired: () => void;
}

const syncLabels: Record<SyncState, string> = {
  connecting: "Подключаем обновления",
  live: "Обновляется автоматически",
  polling: "Проверка каждые 5 секунд",
};

const filters = { all: "Все", critical: "Критичные", repeats: "Повторы" };

function isCritical(item: CaseItem) {
  return item.is_safety_critical || item.priority === "critical";
}

function searchKey(value: string) {
  return value.trim().toLocaleLowerCase("ru").replace(/ё/g, "е").replace(/[–—−]/g, "-");
}

function FreeCase({ item, pendingClaim, onOpen, onClaim }: {
  item: CaseItem;
  pendingClaim: number | null;
  onOpen: QueueProps["onOpen"];
  onClaim: QueueProps["onClaim"];
}) {
  const criticalLabel = "Критический приоритет";
  const rationale = item.priority_rationale.split(" · ").filter((part) =>
    !(isCritical(item) && part === criticalLabel)
    && !(item.is_possible_recurrence && part.toLowerCase() === "возможный повтор")).join(" · ");
  return (
    <li className="staff-queue-row" data-danger={isCritical(item)}>
      <div className="staff-case-cell">
        <button type="button" className="staff-record-title" onClick={() => onOpen(item.id)}>{item.title}</button>
        <p className="staff-record-context">{displayContext(item.location_or_service)}</p>
      </div>
      <div className="staff-rationale" data-tone={isCritical(item) ? "danger" : item.is_possible_recurrence ? "warm" : "neutral"}>
        {isCritical(item) && <strong>{criticalLabel}</strong>}
        {item.is_possible_recurrence && <span>Возможный повтор</span>}
        {rationale && <span>{rationale}</span>}
      </div>
      <button
        type="button"
        className="staff-button"
        disabled={pendingClaim !== null}
        onClick={() => onClaim(item.id)}
        aria-label={`Взять дело «${item.title}»`}
      >
        {pendingClaim === item.id ? "Берём…" : "Взять"}
      </button>
    </li>
  );
}

export function DepartmentQueue({ queue, sync, conflict, pendingClaim, userId, releasing, onOpen, onClaim, onRelease, onExpired }: QueueProps) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<keyof typeof filters>("all");
  const { department, ai_summary: summary, available, in_progress: active } = queue;
  const term = searchKey(query);
  const visible = available.filter((item) =>
    (filter === "all" || (filter === "critical" ? isCritical(item) : item.is_possible_recurrence || item.is_recurring_wave))
    && (!term || searchKey(`${item.title} ${item.location_or_service}`).includes(term)));
  const current = active.filter((item) => item.assigned_to_id === userId).sort((a, b) =>
    (a.claim_expires_at ?? "~").localeCompare(b.claim_expires_at ?? "~"));
  const colleagueCases = active.filter((item) => item.assigned_to_id !== userId);
  const firstExpiry = active.flatMap(({ claim_expires_at }) => claim_expires_at ? [claim_expires_at] : []).sort()[0];
  useClaimExpiration(firstExpiry, onExpired);
  return (
    <div className="staff-queue-view">
      <div className="staff-heading staff-heading--queue">
        <div>
          <p className="staff-heading-label">Очередь отдела <span>{department.id}</span></p>
          <h1>{department.name}</h1>
          {queue.building_scope && <p className="staff-queue-building">{queue.building_scope}</p>}
        </div>
        <span className="staff-sync" data-sync={sync} role="status"><i aria-hidden="true" />{syncLabels[sync]}</span>
      </div>

      {current.length > 0 && <section className="staff-surface staff-active-list" aria-labelledby="staff-active-heading">
        <div className="staff-section-heading">
          <h2 id="staff-active-heading">Ваши задачи в работе</h2><span className="staff-count">{current.length}</span>
        </div>
        <ul>{current.map((item) => <ActiveClaim key={item.id} item={item} releasing={releasing} onOpen={onOpen} onRelease={onRelease} />)}</ul>
      </section>}

      {(summary.total_appeals_merged > 0 || summary.faq_self_resolved > 0 || summary.noise_filtered > 0) && <div className="staff-ai-summary">
        <p><strong>Сводка ИИ</strong><span className="staff-ai-period">{summary.period_label}</span></p>
        <p className="staff-ai-facts">
          {summary.total_appeals_merged > 0 && <span>Объединено в отделе <b>{summary.total_appeals_merged}</b></span>}
          {summary.faq_self_resolved > 0 && <span>FAQ закрыто по ЧГУ <b>{summary.faq_self_resolved}</b></span>}
          {summary.noise_filtered > 0 && <span>Шум отфильтрован по ЧГУ <b>{summary.noise_filtered}</b></span>}
        </p>
      </div>}

      <Feedback text={conflict ?? ""} calm />

      <section className="staff-section staff-surface" aria-labelledby="staff-available">
        <div className="staff-section-heading">
          <h2 id="staff-available">Можно взять</h2><span className="staff-count">{visible.length}</span>
        </div>
        <div className="staff-queue-tools">
          <label className="staff-queue-search">
            <Search size={17} aria-hidden="true" />
            <input type="search" aria-label="Поиск по названию или аудитории" placeholder="Название или аудитория"
              value={query} onChange={(event) => setQuery(event.target.value)} />
          </label>
          <div className="staff-periods" role="group" aria-label="Фильтр очереди">
            {(Object.keys(filters) as (keyof typeof filters)[]).map((value) =>
              <button key={value} type="button" aria-pressed={filter === value} onClick={() => setFilter(value)}>{filters[value]}</button>)}
          </div>
        </div>
        {visible.length > 0
          ? <ul className="staff-queue-list">
            {visible.map((item) => <FreeCase key={item.id} item={item} pendingClaim={pendingClaim} onOpen={onOpen} onClaim={onClaim} />)}
          </ul>
          : <Empty>{available.length ? "По этим условиям дел нет." : "Свободных дел пока нет."}</Empty>}
      </section>

      <section className="staff-section staff-surface" aria-labelledby="staff-performing">
        <div className="staff-section-heading">
          <h2 id="staff-performing">У коллег в работе</h2><span className="staff-count">{colleagueCases.length}</span>
        </div>
        {colleagueCases.length > 0
          ? <CaseList items={colleagueCases} onOpen={onOpen} />
          : <Empty>У коллег пока нет дел в работе.</Empty>}
      </section>
    </div>
  );
}
