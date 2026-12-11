"use client";

import { ArrowRight, LockKeyhole, Mail, RefreshCw } from "lucide-react";
import { useState, type FormEvent } from "react";
import { dateLabel } from "@/lib/labels";
import type { NotifyRequest, OutboxEmail } from "@/lib/types";
import { Modal } from "./modal";

export const emailStatuses: Record<OutboxEmail["status"], { label: string; tone: string }> = {
  sent_smtp: { label: "Отправлено SMTP", tone: "confirmed" },
  outbox_demo: { label: "Демо Outbox", tone: "outbox-demo" },
  failed: { label: "Ошибка SMTP", tone: "amber" },
};

const triggerLabels: Record<OutboxEmail["trigger_type"], string> = {
  manual: "Ручная отправка",
  route: "Маршрутизация",
  escalate: "Эскалация",
  sla_breach: "Эскалация SLA",
};

export function NotifyDialog({ recipient: initialRecipient, busy, error, onSubmit, onClose }: {
  recipient?: string | null;
  busy: boolean;
  error: string;
  onSubmit: (payload: NotifyRequest) => Promise<boolean>;
  onClose: () => void;
}) {
  const [recipient, setRecipient] = useState(initialRecipient?.includes("@") ? initialRecipient : "isadadashev777@gmail.com");
  const [note, setNote] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (await onSubmit({ recipient: recipient.trim() || undefined, note: note.trim() || undefined })) onClose();
  }

  return (
    <Modal title="Уведомить (Email)" onClose={onClose}>
      <form className="modal-form" onSubmit={(event) => void submit(event)}>
        <p className="email-privacy"><LockKeyhole size={17} /> Персональные данные и тексты обращений не включаются в письмо.</p>
        <label>Получатель
          <input type="email" placeholder="По настройкам сервера" value={recipient} disabled={busy} onChange={(event) => setRecipient(event.target.value)} />
        </label>
        <label>Заметка для истории действий
          <textarea rows={2} placeholder="Необязательно" value={note} disabled={busy} onChange={(event) => setNote(event.target.value)} />
        </label>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="button" onClick={onClose}>Отмена</button>
          <button type="submit" className="button primary" disabled={busy}><Mail size={16} /> Отправить</button>
        </div>
      </form>
    </Modal>
  );
}

export function OutboxDialog({ emails, initialEmailId, error, onRetry, onClose, onOpenIncident }: {
  emails?: OutboxEmail[];
  initialEmailId?: number;
  error: string;
  onRetry: () => void;
  onClose: () => void;
  onOpenIncident: (id: number) => void;
}) {
  const [activeId, setActiveId] = useState(initialEmailId);
  const active = emails?.find((item) => item.id === activeId) ?? emails?.[0];
  return (
    <Modal title="Журнал Email" className="outbox-modal" onClose={onClose}>
      {error && <div className="outbox-state" role="alert">{error} <button type="button" className="button" onClick={onRetry}><RefreshCw size={15} /> Повторить</button></div>}
      {!emails && !error && <p className="outbox-state" role="status">Загрузка писем…</p>}
      {emails?.length === 0 && <p className="outbox-state">В журнале пока нет писем.</p>}
      {active && <div className="outbox-layout">
        <ul className="outbox-list" aria-label="Письма">
          {emails?.map((email) => {
            const status = emailStatuses[email.status];
            return <li key={email.id}>
              <button type="button" className="outbox-item" aria-pressed={email.id === active.id} onClick={() => setActiveId(email.id)}>
                <span className={`badge ${status.tone}`}>{status.label}</span>
                <strong>№{email.incident_id} · {triggerLabels[email.trigger_type]}</strong>
                <time dateTime={email.created_at}>{dateLabel(email.created_at)}</time>
              </button>
            </li>;
          })}
        </ul>
        <section className="outbox-preview" aria-label="Предпросмотр письма">
          <h3>{active.subject}</h3>
          <p>Получатель: {active.recipient}</p>
          {active.error_message && <p className="form-error">{active.error_message}</p>}
          <div className="outbox-body">{active.body}</div>
          <button type="button" className="button" onClick={() => onOpenIncident(active.incident_id)}>Открыть проблему <ArrowRight size={15} /></button>
        </section>
      </div>}
    </Modal>
  );
}
