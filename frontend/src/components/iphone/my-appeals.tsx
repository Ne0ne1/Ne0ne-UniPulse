import { ArrowUpRight, Check, ChevronDown, CircleHelp, ClipboardList, Clock3, Mail, MapPin, RefreshCw, Send, Sparkles, Users } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { priorityLabels } from "@/lib/labels";
import type { DisputedAppeal } from "@/lib/types";
import type { ClarificationReceipt, StudentIncident } from "./mobile-api";
import { place, statuses } from "./mobile-content";
import type { TrackedAppeal } from "./mobile-session";

const quickAnswers = [
  "Остальные сайты открывались, не работал только UComplex",
  "Другие сайты тоже не открывались, пропал Wi-Fi",
];

const verdicts: Record<ClarificationReceipt["action"], string> = {
  split_to_new: "Выделено в отдельный инцидент",
  keep: "Связь с инцидентом сохранена",
  update_hypothesis: "Гипотеза обновлена",
};

export interface ClarifiedAppeal {
  item: DisputedAppeal;
  answer: string;
  result: ClarificationReceipt;
}

function Conversation({ item, sent, busy, onClarify, onFocus }: {
  item: DisputedAppeal;
  sent?: ClarifiedAppeal;
  busy: boolean;
  onClarify: (item: DisputedAppeal, answer: string) => void;
  onFocus?: (id: number, externalId: string) => void;
}) {
  const [answer, setAnswer] = useState("");
  const result = sent?.result;
  const stillDisputed = result?.disputed;
  const networkQuestion = /ucomplex|wi-fi|другие сайты/i.test(`${item.text} ${item.clarification_question ?? ""}`);
  const confirmedNetwork = result?.action === "keep" && result.departmentId === "D12" && networkQuestion && !stillDisputed;

  return (
    <article className="um-card um-chat">
      <div className="um-chat-head">
        <span className="um-banner-icon"><Sparkles size={19} /></span>
        <div><h3>UniPulse ИИ</h3><span title={item.external_id}>Обращение {shortId(item.external_id)}</span></div>
        {onFocus && <button type="button" className="um-square" aria-label="Показать связь на графе" disabled={busy}
          onClick={() => onFocus(result?.incidentId ?? item.incident_id, item.external_id)}><ArrowUpRight size={17} /></button>}
      </div>
      <p className="um-chat-bubble um-chat-user">{item.text}</p>
      <p className="um-chat-bubble">{item.clarification_question ?? item.disputed_reason ?? "Что ещё важно знать об этой проблеме?"}</p>
      {sent && result && <>
        <p className="um-chat-bubble um-chat-user">{sent.answer}</p>
        <div className="um-chat-bubble um-verdict" role="status">
          <strong><Check size={16} /> {confirmedNetwork ? "Подтверждён сетевой сбой" : verdicts[result.action]}
            {result.departmentId && ` · ${result.departmentId}`}</strong>
          <p>{result.explanation}</p>
        </div>
      </>}
      {(!sent || stillDisputed) && <>
        {networkQuestion && <div className="um-quick-replies">
          {quickAnswers.map((choice) => <button key={choice} type="button" className="um-secondary" disabled={busy} onClick={() => onClarify(item, choice)}>{choice}</button>)}
        </div>}
        <form className="um-chat-form" onSubmit={(event) => {
          event.preventDefault();
          if (!busy && answer.trim().length >= 2) onClarify(item, answer.trim());
        }}>
          <input aria-label="Ваш ответ" placeholder="Написать ответ…" disabled={busy} value={answer} onChange={(event) => setAnswer(event.target.value)} />
          <button type="submit" className="um-square" aria-label="Отправить уточнение" disabled={busy || answer.trim().length < 2}><Send size={17} /></button>
        </form>
      </>}
    </article>
  );
}

function shortId(externalId: string) {
  return externalId.length > 17 ? `${externalId.slice(0, 15)}…` : externalId;
}

function Timeline({ item, expanded, detail, loading, error, disabled, onToggle, onRefresh }: {
  item: TrackedAppeal;
  expanded: boolean;
  detail?: StudentIncident;
  loading: boolean;
  error: string;
  disabled: boolean;
  onToggle: () => void;
  onRefresh: () => void;
}) {
  const location = detail && place(detail.room, detail.building);
  return (
    <article className="um-card um-timeline-card" data-active={expanded}>
      <button type="button" className="um-timeline-title" aria-expanded={expanded} disabled={disabled} onClick={onToggle}>
        <span>
          <small title={item.external_id}>{shortId(item.external_id)}{item.joined && " · Подтверждение +1"}</small>
          <strong>{item.incident_title}</strong>
        </span>
        <ChevronDown size={17} aria-hidden="true" />
      </button>
      {!expanded && <span className="um-chip um-chip-teal">{statuses[item.status]}</span>}
      {expanded && <>
        <ol className="um-timeline">
          <li>Принято ИИ</li>
          <li>Сгруппировано в проблему №{item.incident_id}</li>
          <li>{item.department ? `Маршрут в подразделение ${item.department}` : "Уточняем подразделение"}</li>
          <li aria-current="step">{statuses[item.status]}</li>
        </ol>
        {detail?.category && <div className="um-chips">
          <span className="um-chip">{detail.category}</span>
          <span className={`um-chip ${detail.priority === "critical" ? "um-chip-red" : ""}`}>{priorityLabels[detail.priority]}</span>
        </div>}
        {location && <span className="um-location"><MapPin size={13} aria-hidden="true" /> {location}</span>}
        {detail?.time_window_label && <span className="um-location"><Clock3 size={13} aria-hidden="true" /> {detail.time_window_label}</span>}
        {!!detail?.appeal_count && <p className="um-confirmations"><Users size={15} aria-hidden="true" /> Обращений: <strong>{detail.appeal_count}</strong></p>}
        {loading && <p className="um-inline-status" role="status">Обновляем статус…</p>}
        {error && <p className="um-error" role="alert">{error}</p>}
        <div className="um-card-actions">
          <button type="button" className="um-square" aria-label="Обновить статус заявки" disabled={disabled || loading} onClick={onRefresh}><RefreshCw size={15} /></button>
        </div>
      </>}
    </article>
  );
}

export function MyAppeals({ items, disputed, clarified, error, busy, selfServed, selected, detail, statusLoading, statusError, onRefresh, onSelect, onClarify, onFocus, onCompose }: {
  items: TrackedAppeal[];
  disputed: DisputedAppeal[] | undefined;
  clarified: ClarifiedAppeal[];
  error: string;
  busy: boolean;
  selfServed: number;
  selected: number | null;
  detail?: StudentIncident;
  statusLoading: boolean;
  statusError: string;
  onRefresh: () => void;
  onSelect: (item: TrackedAppeal) => void;
  onClarify: (item: DisputedAppeal, answer: string) => void;
  onFocus?: (id: number, externalId: string) => void;
  onCompose: () => void;
}) {
  const trackedSection = useRef<HTMLDivElement>(null);
  const selectedItem = items.find((item) => item.appeal_id === selected);
  const sentById = new Map(clarified.map((entry) => [entry.item.appeal_id, entry]));
  const conversations = new Map(clarified.map((entry) => [entry.item.appeal_id, entry.item]));
  disputed?.forEach((item) => conversations.set(item.appeal_id, item));

  useEffect(() => {
    const active = trackedSection.current?.querySelector('[data-active="true"]');
    const scroll = trackedSection.current?.closest(".um-scroll");
    if (selected === null || !active || !scroll) return;
    const card = active.getBoundingClientRect();
    const viewport = scroll.getBoundingClientRect();
    if (viewport.height && (card.top < viewport.top || card.bottom > viewport.bottom)) {
      scroll.scrollBy({
        top: (card.top - viewport.top) * scroll.clientHeight / viewport.height - 12,
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      });
    }
  }, [selected]);

  return (
    <section className="um-page">
      <header className="um-page-head">
        <div><span className="um-kicker"><ClipboardList size={15} /> UniPulse</span><h2>Мои заявки</h2></div>
        <button type="button" className="um-square" aria-label="Обновить заявки" disabled={busy || statusLoading} onClick={onRefresh}><RefreshCw size={17} /></button>
      </header>
      <p className="um-email-hint">
        <Mail size={14} aria-hidden="true" />
        <span>Уведомления о статусе и запросы уточнений автоматически отправляются на вашу почту.</span>
      </p>
      {selfServed > 0 && <p className="um-inline-status" role="status"><Check size={15} /> Решено без заявки: {selfServed}</p>}
      {error && <p className="um-error" role="alert">{error}</p>}
      {conversations.size > 0 && <h3 className="um-section-title"><CircleHelp size={17} /> Уточнения от ИИ</h3>}
      {[...conversations.values()].map((item) => <Conversation key={item.appeal_id}
        item={item} sent={sentById.get(item.appeal_id)} busy={busy} onClarify={onClarify} onFocus={onFocus} />)}
      {items.length > 0 && <div className="um-tracking" ref={trackedSection}>
        <h3 className="um-section-title">Отправленные в этой сессии</h3>
        {items.map((item) => <Timeline key={item.external_id} item={item} expanded={item === selectedItem} detail={item === selectedItem ? detail : undefined}
          loading={statusLoading} error={statusError} disabled={busy}
          onToggle={() => onSelect(item)} onRefresh={onRefresh} />)}
      </div>}
      {!items.length && !conversations.size && <div className="um-card um-empty">
        <span className="um-banner-icon"><ClipboardList size={24} /></span>
        <h3>Здесь появятся ваши заявки</h3>
        <p>Отправьте обращение или подтвердите проблему в «Пульсе», чтобы следить за статусом.</p>
        <button type="button" className="um-primary" disabled={busy} onClick={onCompose}>Сообщить о проблеме</button>
      </div>}
    </section>
  );
}
