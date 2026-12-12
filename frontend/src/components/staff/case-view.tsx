import { ChevronDown, CircleCheck, LockKeyhole, MapPin } from "lucide-react";
import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { authorRoleLabels } from "@/lib/labels";
import { staffError } from "@/lib/staff-api";
import type { CaseDetail, CompleteInput, Completion, Complexity, DeliveryStatus, DraftReply, StaffClient, StaffDepartment, StaffProfile } from "@/lib/staff-api";
import { Back, complexityLabels, Delivery, displayContext, Feedback, staffDate, Status } from "./ui";
import { ClaimControls } from "./claim-controls";
import { useClaimExpiration } from "./workspace-state";
import { CaseAi } from "./case-ai";
import { AiWorking, appendSpeech, VoiceInput } from "./voice-input";

interface CaseViewProps {
  item: CaseDetail;
  profile: StaffProfile;
  departments: StaffDepartment[];
  api: StaffClient;
  returnLabel: string;
  onReturn: () => void;
  onClaim: () => void;
  onComplete: (result: Completion) => void;
  onChange: () => void;
  onExpired: () => void;
  onRelease: (id: number) => void;
  releasing: boolean;
  released?: boolean;
  claiming: boolean;
  conflict?: string;
}

function CaseAppeals({ item }: { item: CaseDetail }) {
  const [original, ...related] = item.appeals;
  function appeal(appeal: CaseDetail["appeals"][number]) {
    const author = appeal.is_anonymous ? "Анонимное обращение" : authorRoleLabels[appeal.author_role ?? ""] ?? "Обращение";
    return <article className="staff-appeal" key={appeal.id}>
      <div>
        <strong>{appeal.external_id ? `${appeal.external_id} · ` : ""}{author}</strong>
        <time dateTime={appeal.timestamp}>{staffDate(appeal.timestamp)}</time>
      </div>
      <p>{appeal.text || "Текст недоступен для этого профиля."}</p>
    </article>;
  }

  return <section className="staff-detail-block" aria-labelledby="staff-appeals">
    <h2 id="staff-appeals">Обращения <span className="staff-count">{item.appeal_count}</span></h2>
    {original ? appeal(original) : <p className="staff-muted">Тексты обращений недоступны для этого профиля.</p>}
    {related.length > 0 && <details className="staff-disclosure">
      <summary>Связанные обращения <span>{related.length}</span><ChevronDown size={16} aria-hidden="true" /></summary>
      <div className="staff-appeal-stack">{related.map(appeal)}</div>
    </details>}
  </section>;
}

function CaseRecurrence({ item }: { item: CaseDetail }) {
  const recurrence = item.recurrence_info;
  if (item.previous_incident_id === null) return null;
  return <section className="staff-recurrence" aria-labelledby="staff-case-recurrence">
      <div>
        <h2 id="staff-case-recurrence">Возможный повтор</h2>
        <p>{recurrence?.elapsed_label
          ? `Между закрытием предыдущего дела и новым обращением прошло: ${recurrence.elapsed_label}.`
          : "Ранее поступало похожее обращение."}</p>
        {recurrence?.previous_resolution_summary && <p><strong>Предыдущий итог</strong> {recurrence.previous_resolution_summary}</p>}
        {recurrence?.previous_verification_note && <p><strong>Предыдущая проверка</strong> {recurrence.previous_verification_note}</p>}
      </div>
    </section>;
}

function CaseCollaboration({ item, departments, api, isOwner, kind, onChange }: Pick<CaseViewProps, "item" | "departments" | "api" | "onChange"> & {
  isOwner: boolean;
  kind: "help" | "clarification";
}) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [delivery, setDelivery] = useState<DeliveryStatus>();
  const [routedTo, setRoutedTo] = useState("");
  const lock = useRef(false);
  const active = item.status !== "resolved";
  const canSend = active && isOwner;
  const clarification = kind === "clarification";
  const clarificationNote = clarification ? item.clarification_note : null;
  const requests = clarification ? [] : item.help_requests;
  const action = clarification ? "Уточнить у заявителя" : "Нужна помощь другого отдела";
  const maxLength = clarification ? 4000 : 2000;

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (lock.current || !note.trim()) return;
    lock.current = true;
    setPending(true);
    setError("");
    try {
      if (clarification) {
        const response = await api.clarification(item.id, note.trim());
        setDelivery(response.notification.status);
      } else {
        const request = await api.requestHelp(item.id, { note: note.trim() });
        const name = request.target_department_name ??
          departments.find(({ id }) => id === request.target_department_id)?.name ?? request.target_department_id;
        setRoutedTo(name);
      }
      setNote("");
      setOpen(false);
      onChange();
    } catch (failure) {
      setError(staffError(failure));
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  if (!canSend && !requests.length && !clarificationNote) return null;
  return <section className="staff-detail-block staff-collaboration">
    <div className="staff-collaboration-heading">
      {(open || requests.length > 0 || clarificationNote) &&
        <h2>{clarification ? "Уточнение заявителю" : "Запросы о помощи"}</h2>}
      {canSend && <button type="button" className="staff-text-action" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? "Свернуть форму" : action}
      </button>}
    </div>
    {clarificationNote && <p className="staff-history-summary">{clarificationNote}</p>}
    {delivery && <Delivery status={delivery} />}
    {routedTo && <p className="staff-help-confirmation" role="status">Запрос направлен · {routedTo}</p>}
    {requests.length > 0 && <ul className="staff-detail-requests">{requests.map((request) => (
      <li key={request.id}>
        <strong>{request.target_department_name ?? departments.find(({ id }) => id === request.target_department_id)?.name ?? request.target_department_id}</strong>
        <span className="staff-tag" data-tone={request.status === "closed" ? "done" : "neutral"}>{request.status === "closed" ? "Закрыт" : "Открыт"}</span>
        <p>{request.note}</p>
      </li>
    ))}</ul>}
    {open && canSend && <form className="staff-form staff-inset-form" onSubmit={(event) => void send(event)}>
      <Feedback text={error} />
      <label htmlFor={`staff-${kind}-note`}>{clarification ? "Что уточнить" : "Что происходит на месте?"}</label>
      <div className="staff-voice-field">
        <textarea id={`staff-${kind}-note`} rows={3} value={note} onChange={(event) => setNote(event.target.value)}
          required maxLength={maxLength} disabled={pending}
          placeholder={clarification ? undefined : "Например, в аудитории искрит розетка"} />
        <VoiceInput label="Продиктовать запрос" disabled={pending}
          onTranscript={(text) => setNote((current) => appendSpeech(current, text, maxLength))} />
      </div>
      <div className="staff-actions">
        <button className="staff-button" type="submit" disabled={pending || !note.trim()}>
          {pending ? "Отправляем…" : "Отправить запрос"}
        </button>
      </div>
    </form>}
  </section>;
}

function CaseCompletion({ item, canComplete, api, onComplete, onChange }: Pick<CaseViewProps, "item" | "api" | "onComplete" | "onChange"> & { canComplete: boolean }) {
  const [summary, setSummary] = useState("");
  const [complexity, setComplexity] = useState<Complexity | "">(
    item.is_safety_critical || item.priority === "critical" ? "high" : "",
  );
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const lock = useRef(false);
  const [submission, setSubmission] = useState<CompleteInput | null>(null);
  const [drafting, setDrafting] = useState(false);
  const [draft, setDraft] = useState<DraftReply>();

  async function generateDraft() {
    const notes = summary.trim();
    if (lock.current || !notes || notes.length > 2000) return;
    lock.current = true;
    setDrafting(true);
    setError("");
    try {
      const result = await api.draftReply(item.id, notes);
      setSubmission(null);
      setDraft(result);
      setSummary(result.draft);
    } catch (failure) {
      setError(staffError(failure));
    } finally {
      lock.current = false;
      setDrafting(false);
    }
  }

  async function complete(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (lock.current || !summary.trim()) return;
    lock.current = true;
    setPending(true);
    setError("");
    try {
      let payload = submission;
      if (!payload) {
        payload = {
          resolution_summary: summary,
          complexity_level: complexity || null,
          idempotency_key: globalThis.crypto?.randomUUID?.() ?? `case-${item.id}-${Date.now()}-${Math.random()}`,
        };
        setSubmission(payload);
      }
      const result = await api.complete(item.id, payload);
      onComplete(result);
      onChange();
    } catch (failure) {
      setError(staffError(failure));
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  if (item.status === "resolved" && !submission) {
    return <section className="staff-detail-block">
      <h2 className="staff-resolved-title"><CircleCheck size={20} aria-hidden="true" />Дело завершено</h2>
      {item.resolution_summary && <><h3>Ответ заявителю</h3><p className="staff-history-summary">{item.resolution_summary}</p></>}
      <p className="staff-completion-meta">Сложность: {complexityLabels[item.complexity_level ?? "unrated"]}</p>
      <Delivery status={item.notification_status} />
    </section>;
  }
  if (!canComplete && !submission) return null;

  return <section className="staff-detail-block">
    <form className="staff-form staff-complete-form" onSubmit={(event) => void complete(event)}>
      <div className="staff-draft-heading">
        <label className="staff-complete-label" htmlFor="staff-applicant-reply">Что вы сделали?</label>
        {canComplete && <button type="button" className="staff-text-action" onClick={() => void generateDraft()}
          disabled={pending || drafting || !summary.trim() || summary.trim().length > 2000}>
          Оформить ответ через ИИ
        </button>}
      </div>
      <div className="staff-voice-field">
        <textarea id="staff-applicant-reply" rows={3} value={summary} onChange={(event) => {
          setSubmission(null);
          setSummary(event.target.value);
        }} placeholder="Например, перезагрузил свитч, всё работает" disabled={pending || drafting || item.status === "resolved"} required maxLength={4000} />
        <VoiceInput label="Продиктовать, что вы сделали" disabled={pending || drafting || item.status === "resolved"}
          onTranscript={(text) => {
            setSubmission(null);
            setSummary((current) => appendSpeech(current, text, 4000));
          }} />
      </div>
      {drafting && <AiWorking />}
      {draft && <p className="staff-draft-note" role="status">
        {draft.llm_mode === "ollama" && draft.model ? `ИИ · ${draft.model}` : "Шаблон ответа"}
        <span>Проверьте текст перед отправкой.</span>
      </p>}
      <Feedback text={error} />
      <div className="staff-complete-actions">
        <label>Сложность <span className="staff-optional">необязательно</span>
          <select value={complexity} disabled={pending || item.status === "resolved"} onChange={(event) => {
            setSubmission(null);
            setComplexity(event.target.value as Complexity | "");
          }}>
            <option value="">Не оценена</option>
            {(["low", "medium", "high"] as const).map((value) => <option key={value} value={value}>{complexityLabels[value]}</option>)}
          </select>
        </label>
        <button className="staff-button staff-button--primary" type="submit" disabled={pending || drafting || !summary.trim()}>
          <CircleCheck size={17} aria-hidden="true" />
          {pending ? "Завершаем…" : item.status === "resolved" ? "Получить подтверждение" : "Завершить дело"}
        </button>
      </div>
    </form>
  </section>;
}

export function CaseView(props: CaseViewProps) {
  const { item, profile, returnLabel, onReturn, onClaim, claiming, conflict } = props;
  useClaimExpiration(item.claim_expires_at, props.onExpired);
  const isPrivate = item.is_sensitive_conflict || item.executive_owner_role !== null;
  const isOwner = item.assigned_to_id === profile.user_id;
  const isResolved = item.status === "resolved";
  const canClaim = !isResolved && !item.assigned_to_id && (isPrivate ? profile.role !== "employee" : profile.role === "employee");
  const location = item.context_kind === "field"
    ? [item.building, item.room && `Помещение ${item.room}`].filter(Boolean).join(" · ")
    : displayContext(item.location_or_service);
  const dateIncluded = item.location_or_service.includes(item.request_date);
  const serviceTitle = item.location_or_service.replace(/\s*·\s*\d{4}-\d{2}-\d{2}$/, "");
  const title = item.context_kind === "administrative" && dateIncluded && /(?:\.{3}|…)\s*$/.test(item.title)
    ? serviceTitle
    : item.title;

  return (
    <div className="staff-detail staff-detail--workspace">
      <Back onClick={onReturn}>{returnLabel}</Back>
      <Feedback text={conflict ?? ""} calm />
      {props.released && <div className="staff-release-status" role="status">
        <CircleCheck size={17} aria-hidden="true" />Дело возвращено в очередь
      </div>}
      <div className="staff-case-layout">
        <div className="staff-surface staff-case-main">
          <header className="staff-case-header">
            <div className="staff-case-meta">
              <span className="staff-muted">Дело №{item.id}</span>
              {item.is_safety_critical && <span className="staff-tag" data-tone="danger">Опасность для людей</span>}
              {isPrivate && <span className="staff-tag" data-tone="neutral"><LockKeyhole size={13} aria-hidden="true" />Конфиденциально</span>}
            </div>
            <h1>{title}</h1>
            {item.summary && item.summary !== title && <p className="staff-case-summary">{item.summary}</p>}
            {item.merge_rationale && item.appeal_count > 1 && <p className="staff-muted">
              {item.is_hypothesis ? "Гипотеза ИИ (проверяется сотрудником): " : "Почему объединено ИИ: "}
              {item.merge_rationale}
            </p>}
            <div className="staff-case-owner">
              <div className="staff-case-location">
                <MapPin size={17} aria-hidden="true" />
                <span>{location}{item.context_kind === "administrative" && !dateIncluded && ` · ${staffDate(item.request_date)}`}</span>
              </div>
            </div>
            {canClaim && <div className="staff-actions">
              <button type="button" className="staff-button staff-button--primary" onClick={onClaim} disabled={claiming}>{claiming ? "Берём…" : "Взять"}</button>
            </div>}
          </header>
          <CaseRecurrence item={item} />
          <CaseAppeals item={item} />
          <CaseCompletion item={item} api={props.api} onComplete={props.onComplete} onChange={props.onChange} canComplete={isOwner && !isResolved} />
        </div>
        <aside className="staff-surface staff-case-aside" aria-label="Статус и инструменты дела">
          <section className="staff-case-status" aria-label="Статус и бронь">
            <Status item={item} />
            <p>{item.assigned_to_name ? `Исполнитель: ${item.assigned_to_name}` : "Исполнитель не назначен"}</p>
            {isOwner && !isResolved && <div className="staff-active-actions">
              <ClaimControls item={item} onRelease={props.onRelease} releasing={props.releasing} />
            </div>}
          </section>
          <CaseAi id={item.id} api={props.api} />
          {!isPrivate && <CaseCollaboration item={item} departments={props.departments} api={props.api} onChange={props.onChange}
            isOwner={isOwner} kind="help" />}
          <CaseCollaboration item={item} departments={props.departments} api={props.api} onChange={props.onChange}
            isOwner={isOwner} kind="clarification" />
        </aside>
      </div>
    </div>
  );
}
