"use client";

import {
  ArrowUpCircle, BadgeCheck, BookOpen, ChevronDown, CircleHelp, FileText, GitMerge,
  GitPullRequest, History, ListChecks, LockKeyhole, Mail, Send, Sparkles, Timer,
} from "lucide-react";
import { useState, type FormEvent } from "react";
import type { IncidentAction } from "@/lib/api";
import { dateLabel, eventLabels, percent, priorityLabels, roleLabels, sourceLabels, statusLabels } from "@/lib/labels";
import type { AppealDetail, DepartmentIn, IncidentDetail, IncidentStatus, IncidentSummary, NotifyRequest, PrivacyRole } from "@/lib/types";
import { ClarificationForm } from "./clarification-form";
import { EvidenceGraph } from "./evidence-graph";
import { IncidentBadges } from "./queue";
import { Modal } from "./modal";
import { NotifyDialog } from "./email-dialogs";

type ChoiceAction = "route" | "merge_into" | "status_change";

const choiceTitles: Record<ChoiceAction, string> = {
  route: "Маршрутизировать",
  merge_into: "Объединить с…",
  status_change: "Изменить статус",
};

function ActionDialog({ action, detail, departments, incidents, busy, actionError, onClose, onAction }: {
  action: ChoiceAction;
  detail: IncidentDetail;
  departments: DepartmentIn[];
  incidents: IncidentSummary[];
  busy: boolean;
  actionError?: string;
  onClose: () => void;
  onAction: (action: IncidentAction) => Promise<boolean>;
}) {
  const options = action === "route"
    ? departments.map((department) => ({ value: department.id, label: department.name }))
    : action === "merge_into"
      ? incidents.filter((item) => item.id !== detail.id && item.status !== "resolved")
        .map((item) => ({ value: String(item.id), label: `№${item.id} · ${item.title} (${item.appeal_count} обр.)` }))
      : Object.entries(statusLabels).map(([value, label]) => ({ value, label }));
  const [value, setValue] = useState(action === "route" ? detail.recommended_department_id : action === "status_change" ? detail.status : "");
  const title = choiceTitles[action];
  const fieldLabel = action === "route" ? "Подразделение" : action === "merge_into" ? "Целевая проблема" : "Новый статус";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    let payload: IncidentAction;
    switch (action) {
      case "route":
        payload = { action, department_id: value };
        break;
      case "merge_into":
        payload = { action, target_incident_id: Number(value) };
        break;
      case "status_change":
        payload = value === "reopened" ? { action: "reopen" } : { action, status: value as IncidentStatus };
        break;
    }
    if (await onAction(payload)) onClose();
  }

  return (
    <Modal title={title} onClose={onClose}>
      <form className="modal-form" onSubmit={(event) => void submit(event)}>
        <label>{fieldLabel}
          <select required disabled={busy || options.length === 0} value={value} onChange={(event) => setValue(event.target.value)}>
            <option value="" disabled>Выберите из списка</option>
            {options.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}
          </select>
        </label>
        {options.length === 0 && <p>Нет доступных вариантов.</p>}
        {actionError && <p className="form-error" role="alert">{actionError}</p>}
        <div className="modal-actions">
          <button type="button" className="button" onClick={onClose}>Отмена</button>
          <button type="submit" className="button primary" disabled={busy || !options.some((option) => option.value === value) || (action === "status_change" && value === detail.status)}>{action === "status_change" ? "Сохранить статус" : title.replace(" с…", "")}</button>
        </div>
      </form>
    </Modal>
  );
}

function AppealCard({ appeal, active, canEdit, canSplit, busy, onSplit, onClarify }: {
  appeal: AppealDetail;
  active: boolean;
  canEdit: boolean;
  canSplit: boolean;
  busy: boolean;
  onSplit: () => void;
  onClarify: (text: string) => Promise<boolean>;
}) {
  const [original, setOriginal] = useState(false);

  return (
    <article id={`appeal-${appeal.id}`} tabIndex={-1} className={`appeal-card ${appeal.is_disputed ? "appeal-disputed" : ""} ${active ? "appeal-active" : ""}`}>
      <header className="appeal-header">
        <div className="appeal-id"><FileText size={17} /> <h4>{appeal.external_id}</h4></div>
        <time dateTime={appeal.timestamp}>{dateLabel(appeal.timestamp)}</time>
        {appeal.is_disputed && <span className="badge amber">Спорная связь</span>}
        {appeal.pii_detected.length > 0 && <span className="badge neutral" title="В обращении есть персональные данные">Персональные данные</span>}
        {appeal.is_anonymous && <span className="badge neutral">Анонимно</span>}
      </header>
      <p className="appeal-text">{original ? appeal.text : appeal.redacted_text}</p>
      {canEdit && appeal.pii_detected.length > 0 && (
        <button type="button" className="text-button" aria-pressed={original} onClick={() => setOriginal(!original)}>{original ? "Скрыть оригинал" : "Показать оригинал"}</button>
      )}
      <div className="appeal-link">
        {appeal.link_reason && <p>{appeal.link_reason}</p>}
        {appeal.similarity_score !== null && <span className="badge neutral">Сходство {percent(appeal.similarity_score)}</span>}
      </div>
      {appeal.is_disputed && (canEdit || appeal.disputed_reason || appeal.clarification_question) && (
        <div className="disputed-box">
          <div className="disputed-title"><CircleHelp size={17} /> Почему связь спорная</div>
          {appeal.disputed_reason && <p>{appeal.disputed_reason}</p>}
          {appeal.clarification_question && <p><strong>Вопрос для уточнения</strong><br />{appeal.clarification_question}</p>}
          {canEdit && <ClarificationForm label="Ответить на уточнение вживую" busy={busy} onSubmit={onClarify} />}
        </div>
      )}
      {appeal.clarification_answer && <p><strong>Уточнение</strong><br />{appeal.clarification_answer}</p>}
      {canSplit && (
        <button type="button" className="button split-button" disabled={busy} onClick={onSplit}><GitPullRequest size={15} /> Отделить в новую проблему</button>
      )}
    </article>
  );
}

export function IncidentCard({
  detail, role, departments, incidents, busy, actionError, onAction, onClarify, onNotify, onSla,
}: {
  detail: IncidentDetail;
  role: PrivacyRole;
  departments: DepartmentIn[];
  incidents: IncidentSummary[];
  busy: boolean;
  actionError?: string;
  onAction: (action: IncidentAction) => Promise<boolean>;
  onClarify: (appealId: number, text: string) => Promise<boolean>;
  onNotify: (payload: NotifyRequest) => Promise<boolean>;
  onSla: () => void;
}) {
  const [dialog, setDialog] = useState<ChoiceAction | "notify" | null>(null);
  const [activeAppeal, setActiveAppeal] = useState<number | null>(null);

  function showAppeal(id: number) {
    setActiveAppeal(id);
    const target = document.getElementById(`appeal-${id}`);
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
      block: "nearest",
    });
  }

  const confirmed = detail.locked_by_human && !detail.is_hypothesis;
  const canEdit = role === "staff";

  return (
    <article className="panel detail-panel" aria-labelledby="incident-title">
      {detail.role_notice && <p className="email-privacy role-notice"><LockKeyhole size={17} /> {detail.role_notice}</p>}
      <header className="incident-header">
        <div className="incident-meta">
          <span>Проблема №{detail.id}{detail.category && <> <span aria-hidden="true">·</span> {detail.category}</>}</span>
          <span className="status-label"><span /> {statusLabels[detail.status]}</span>
        </div>
        <h2 id="incident-title">{detail.title}</h2>
        {role !== "student" && <div className="incident-badges">
          <IncidentBadges item={detail} />
          {detail.priority !== "critical" && <span className="badge neutral">Приоритет · {priorityLabels[detail.priority]}</span>}
        </div>}
        {detail.summary && <p className="incident-summary">{detail.summary}</p>}
      </header>
      {role !== "student" && <>
      {detail.is_hypothesis && (
        <div className="hypothesis-banner"><Sparkles size={17} /> Причина и объединение являются гипотезой ИИ до подтверждения сотрудником.</div>
      )}
      {confirmed && <div className="confirmed-banner"><LockKeyhole size={16} /> Проблема подтверждена сотрудником.</div>}
      {canEdit && <div className="incident-actions" aria-label="Действия с проблемой">
        {!confirmed && <button type="button" className="button primary" disabled={busy} onClick={() => void onAction({ action: "confirm" })}><BadgeCheck size={17} /> Подтвердить</button>}
        <button type="button" className="button" disabled={busy} onClick={() => setDialog("route")}><Send size={15} /> Маршрутизировать</button>
        <button type="button" className="button" disabled={busy} onClick={() => setDialog("merge_into")}><GitMerge size={16} /> Объединить с…</button>
        <button type="button" className="button" disabled={busy} onClick={() => void onAction({ action: "escalate" })}><ArrowUpCircle size={16} /> Эскалировать</button>
        <button type="button" className="button" disabled={busy} onClick={() => setDialog("status_change")}>Статус <ChevronDown size={15} /></button>
        <button type="button" className="button" disabled={busy} onClick={() => setDialog("notify")}><Mail size={16} /> Уведомить (Email)</button>
        <button type="button" className="button" disabled={busy} onClick={onSla}><Timer size={16} /> Симуляция SLA</button>
      </div>}
      <EvidenceGraph detail={detail} activeAppeal={activeAppeal} onAppeal={showAppeal} />

      <section className="detail-section" aria-labelledby="appeals-title">
        <h3 id="appeals-title"><FileText size={19} /> Обращения <span className="queue-count">{detail.appeal_count}</span></h3>
        <div className="appeals-list">
          {detail.appeals.map((appeal) => (
            <AppealCard
              key={appeal.id}
              appeal={appeal}
              active={appeal.id === activeAppeal}
              canEdit={canEdit}
              canSplit={canEdit && detail.appeal_count >= 2}
              busy={busy}
              onSplit={() => void onAction({ action: "split_appeal", appeal_id: appeal.id })}
              onClarify={(text) => onClarify(appeal.id, text)}
            />
          ))}
        </div>
      </section>

      <section className="detail-section" aria-labelledby="reason-title">
        <h3 id="reason-title"><ListChecks size={20} /> Обоснование и рекомендация</h3>
        <div className="rationale-grid">
          <div><h4>Основание группировки</h4><p>{detail.grouping_rationale || "Обоснование пока отсутствует."}</p></div>
          <div><h4>Следующее действие</h4><p>{detail.recommended_action || "Рекомендации пока отсутствуют."}</p></div>
        </div>
      </section>

      <section className="detail-section" aria-labelledby="sources-title">
        <h3 id="sources-title"><BookOpen size={19} /> Источники RAG</h3>
        {detail.rag_sources.length ? (
          <ul className="source-list">
            {detail.rag_sources.map((source) => (
              <li key={source.doc_id}>
                <span className="badge neutral">{sourceLabels[source.source_type]}</span>
                <h4>{source.title}</h4>
                <p>{source.snippet}</p>
              </li>
            ))}
          </ul>
        ) : <p className="muted">Источники не найдены.</p>}
      </section>

      {canEdit && <details className="detail-section audit">
        <summary><History size={19} /> История действий <span className="queue-count">{detail.events.length}</span><ChevronDown size={16} className="audit-chevron" /></summary>
        {detail.events.length ? (
          <ol className="audit-list">
            {[...detail.events].reverse().map((event) => (
              <li key={event.id}>
                <strong>{eventLabels[event.event_type] ?? "Карточка обновлена"}</strong>
                <span>{roleLabels[event.actor_role]} · <time dateTime={event.created_at}>{dateLabel(event.created_at)}</time></span>
                {event.note && <p>{event.note}</p>}
              </li>
            ))}
          </ol>
        ) : <p className="muted">Действий пока нет.</p>}
      </details>}
      </>}

      {canEdit && dialog === "notify" && (
        <NotifyDialog
          recipient={departments.find(({ id }) => id === detail.recommended_department_id)?.escalation_contact}
          busy={busy}
          error={actionError ?? ""}
          onSubmit={onNotify}
          onClose={() => setDialog(null)}
        />
      )}
      {canEdit && dialog && dialog !== "notify" && (
        <ActionDialog key={dialog} action={dialog} detail={detail} departments={departments} incidents={incidents} busy={busy} actionError={actionError} onClose={() => setDialog(null)} onAction={onAction} />
      )}
    </article>
  );
}
