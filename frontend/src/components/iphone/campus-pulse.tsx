import { Activity, ArrowUpRight, Clock3, MapPin, MessageSquare, Plus, RefreshCw, Repeat2, Users } from "lucide-react";
import { useState } from "react";
import { place } from "./mobile-content";
import type { CampusPulseItem } from "./mobile-api";

interface PulseProps {
  items: CampusPulseItem[] | undefined;
  loading: boolean;
  error: string;
  busy: boolean;
  activeId?: number;
  joined: ReadonlySet<number>;
  onRefresh: () => void;
  onFocus: (id: number) => void;
  onJoin: (id: number, comment?: string) => void;
  onCompose: () => void;
}

function PulseCard({ item, joined, busy, active, onFocus, onJoin }: {
  item: CampusPulseItem;
  joined: boolean;
  busy: boolean;
  active: boolean;
  onFocus: PulseProps["onFocus"];
  onJoin: PulseProps["onJoin"];
}) {
  const [addingComment, setAddingComment] = useState(false);
  const [comment, setComment] = useState("");
  const location = place(item.room, item.building);

  return (
    <article className="um-card um-pulse-card" data-active={active}>
      <button type="button" className="um-pulse-title" aria-pressed={active} onClick={() => onFocus(item.id)} disabled={busy}>
        <strong>{item.title}</strong><ArrowUpRight size={16} aria-hidden="true" />
      </button>
      {location && <span className="um-location"><MapPin size={14} /> {location}</span>}
      {item.time_window_label?.trim() && (
        <span className="um-location um-wave-time"><Clock3 size={13} aria-hidden="true" /> {item.time_window_label}</span>
      )}
      <div className="um-chips">
        <span className="um-chip um-chip-teal" title={item.recommended_department_name}>{item.recommended_department_id}</span>
        {item.priority === "critical" && <span className="um-chip um-chip-red">CRITICAL</span>}
        {item.is_recurring_wave && <span className="um-chip um-chip-amber" title={item.recurrence_label ?? undefined}><Repeat2 size={13} /> Повторная волна</span>}
      </div>
      <p className="um-confirmations"><Users size={15} /> Уже сообщили: <strong>{item.appeal_count} чел.</strong></p>
      {addingComment && !joined && <input aria-label="Комментарий к подтверждению" placeholder="Короткий комментарий" maxLength={300} value={comment} onChange={(event) => setComment(event.target.value)} />}
      <div className="um-card-actions">
        <button type="button" className="um-primary" disabled={busy || joined} onClick={() => onJoin(item.id, comment.trim() || undefined)}>
          <Plus size={16} /> {joined ? "Вы подтвердили" : "У меня тоже (+1)"}
        </button>
        {!joined && <button type="button" className="um-square" aria-label="Добавить комментарий" aria-expanded={addingComment} disabled={busy} onClick={() => setAddingComment(!addingComment)}><MessageSquare size={17} /></button>}
      </div>
    </article>
  );
}

export function CampusPulse({ items, loading, error, busy, activeId, joined, onRefresh, onFocus, onJoin, onCompose }: PulseProps) {
  return (
    <section className="um-page">
      <header className="um-page-head">
        <div><span className="um-kicker"><Activity size={15} /> UniPulse</span><h2>Пульс кампуса ЧГУ</h2></div>
        <button type="button" className="um-square" aria-label="Обновить пульс" disabled={loading || busy} onClick={onRefresh}><RefreshCw size={17} /></button>
      </header>
      <p className="um-intro">Подтвердите знакомую проблему, чтобы её учли в общей заявке.</p>
      {loading && <p className="um-inline-status" role="status">Обновляем проблемы кампуса…</p>}
      {error && <p className="um-error" role="alert">{error}</p>}
      {!loading && !error && !items?.length && <div className="um-card um-empty">
        <span className="um-banner-icon"><Activity size={24} /></span>
        <h3>Пока всё спокойно</h3>
        <p>Загрузите демо в кабинете сотрудника или отправьте первое обращение.</p>
        <button type="button" className="um-primary" onClick={onCompose}>Сообщить о проблеме</button>
      </div>}
      {items?.map((item) => <PulseCard key={item.id} item={item} active={activeId === item.id} joined={joined.has(item.id)} busy={busy} onFocus={onFocus} onJoin={onJoin} />)}
    </section>
  );
}
