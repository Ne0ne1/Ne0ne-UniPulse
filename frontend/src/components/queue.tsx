"use client";

import {
  AlertTriangle, ChevronRight, CircleCheck, Clock3, Inbox, Link2, LockKeyhole, MapPin, Search, Sparkles,
} from "lucide-react";
import { intentLabels, percent, priorityLabels, statusLabels } from "@/lib/labels";
import type { DepartmentIn, IncidentFilters, IncidentStatus, IncidentSummary, PrivacyRole } from "@/lib/types";

const quickFilters = {
  all: "Все",
  critical: "Критические",
  disputed: "Спорные",
};

export type QueueFilter = keyof typeof quickFilters | "recurring";

type QueueRole = Exclude<PrivacyRole, "student">;

export function isRecurring(item: IncidentSummary) {
  return item.is_recurring_wave || item.reopen_count > 0;
}

export function IncidentBadges({ item }: { item: IncidentSummary }) {
  const critical = item.is_safety_critical || item.priority === "critical";
  return (
    <span className="badge-row">
      {critical && <span className="badge critical"><AlertTriangle size={13} /> {item.is_safety_critical ? "CRITICAL • Безопасность" : "CRITICAL"}</span>}
      <span className={`badge intent intent-${item.intent_type}`}>{intentLabels[item.intent_type]}</span>
      {item.is_hypothesis && <span className="badge amber"><Sparkles size={12} /> Гипотеза ИИ</span>}
      {item.locked_by_human && !item.is_hypothesis && <span className="badge confirmed"><LockKeyhole size={12} /> Подтверждено</span>}
      {item.has_disputed_links && <span className="badge amber"><Link2 size={12} /> Спорная связь</span>}
    </span>
  );
}

function QueueCard({ item, role, selected, onSelect }: {
  item: IncidentSummary;
  role: QueueRole;
  selected: boolean;
  onSelect: () => void;
}) {
  const location = role === "staff" ? [item.building, item.room && `Ауд. ${item.room}`].filter(Boolean).join(" · ") : "";
  return (
    <li>
      <button type="button" className="queue-card" aria-current={selected ? "true" : undefined} onClick={onSelect}>
        <IncidentBadges item={item} />
        <span className="queue-card-title">
          {role === "staff" ? item.title : `№${item.id} · ${item.category}`}
          <ChevronRight size={17} aria-hidden="true" />
        </span>
        <span className="queue-meta">
          <span>{item.appeal_count} обр.</span>
          {location && <span><MapPin size={13} /> {location}</span>}
          {item.time_window_label && <span><Clock3 size={13} /> {item.time_window_label}</span>}
        </span>
        <span className="queue-route">
          {item.recommended_department_id && <span className="department-code" title={item.recommended_department_name}>{item.recommended_department_id}</span>}
          {item.is_recurring_wave && <span className="badge recurrence">↻ Повторная волна</span>}
          {item.route_is_conditional && <span className="badge conditional"><AlertTriangle size={11} /> Условный маршрут</span>}
        </span>
        <span className="queue-footer">
          <span><CircleCheck size={13} /> {statusLabels[item.status]}</span>
          <span title="Приоритет и уверенность ИИ">{item.priority !== "critical" && <>{priorityLabels[item.priority]} · </>}{percent(item.confidence)}</span>
        </span>
      </button>
    </li>
  );
}

export function Queue({ items, role, selected, total, loading, search, filters, quick, categories, departments, onSelect, onQuick, onSearch, onFilter }: {
  items: IncidentSummary[];
  role: QueueRole;
  selected: number | null;
  total: number;
  loading: boolean;
  search: string;
  filters: IncidentFilters;
  quick: QueueFilter;
  categories: string[];
  departments: DepartmentIn[];
  onSelect: (id: number) => void;
  onQuick: (quick: QueueFilter) => void;
  onSearch: (search: string) => void;
  onFilter: (filters: IncidentFilters) => void;
}) {
  return (
    <section className="panel queue-panel" aria-labelledby="queue-title">
      <div className="queue-head">
        <div className="section-heading">
          <h2 id="queue-title">Очередь проблем</h2>
          <span className="queue-count" aria-label={`Показано ${items.length} из ${total}`}>
            {items.length === total ? total : `${items.length} / ${total}`}
          </span>
        </div>
        {role === "staff" && <label className="search-field">
          <Search size={17} aria-hidden="true" />
          <input type="search" placeholder="Поиск по названию или месту" aria-label="Поиск проблем" value={search} onChange={(event) => onSearch(event.target.value)} />
        </label>}
        <div className="quick-filters" role="group" aria-label="Быстрые фильтры">
          {Object.entries(quickFilters).map(([key, label]) => (
            <button type="button" className="filter-chip" key={key} aria-pressed={key === quick} onClick={() => onQuick(key as keyof typeof quickFilters)}>{label}</button>
          ))}
        </div>
        <div className="queue-selects">
          <select aria-label="Категория" value={filters.category ?? ""} onChange={(event) => onFilter({ ...filters, category: event.target.value })}>
            <option value="">Категория</option>
            {categories.map((category) => <option key={category}>{category}</option>)}
          </select>
          <select aria-label="Подразделение" value={filters.department_id ?? ""} onChange={(event) => onFilter({ ...filters, department_id: event.target.value })}>
            <option value="">Подразделение</option>
            {departments.map(({ id, name }) => <option key={id} value={id}>{id} · {name}</option>)}
          </select>
          <select aria-label="Статус" value={filters.status ?? ""} onChange={(event) => onFilter({ ...filters, status: (event.target.value || undefined) as IncidentStatus | undefined })}>
            <option value="">Статус</option>
            {Object.entries(statusLabels).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
          </select>
        </div>
      </div>
      <div className="queue-scroll" aria-busy={loading}>
        {items.length > 0 ? (
          <ul className="queue-list">
            {items.map((item) => <QueueCard key={item.id} item={item} role={role} selected={selected === item.id} onSelect={() => onSelect(item.id)} />)}
          </ul>
        ) : (
          <div className="queue-empty">
            <Inbox size={24} aria-hidden="true" />
            <p>{loading ? "Загрузка очереди…" : total > 0 ? "По фильтрам ничего не найдено" : "Очередь пока пуста"}</p>
          </div>
        )}
      </div>
    </section>
  );
}
