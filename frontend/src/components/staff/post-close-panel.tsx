import { ArrowLeft, CircleCheck } from "lucide-react";
import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { staffError } from "@/lib/staff-api";
import type { Completion, PostCloseAnswer } from "@/lib/staff-api";
import { Delivery, Feedback } from "./ui";
import { appendSpeech, VoiceInput } from "./voice-input";

export function PostClosePanel({ result, returnLabel, onReturn, onSave }: {
  result: Completion;
  returnLabel: string;
  onReturn: () => void;
  onSave: (answers: PostCloseAnswer[]) => Promise<unknown>;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const lock = useRef(false);
  const answers = result.post_close_questions.flatMap(({ id, question }) => {
    const answer = values[id]?.trim();
    return answer ? [{ question_id: id, question, answer }] : [];
  });

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (lock.current || !answers.length) return;
    lock.current = true;
    setPending(true);
    setError("");
    try {
      await onSave(answers);
      setSaved(true);
    } catch (failure) {
      setError(staffError(failure));
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  return (
    <div className="staff-detail">
      <section className="staff-surface staff-post-result">
        <div className="staff-completed-hero">
          <CircleCheck size={30} aria-hidden="true" />
          <div><h1>Дело завершено</h1><p>{result.case.title}</p></div>
          <Delivery status={result.notification?.status ?? result.case.notification_status} />
        </div>
        {result.case.resolution_summary && <div className="staff-post-reply">
          <h2>Ответ заявителю</h2><p>{result.case.resolution_summary}</p>
        </div>}
        <div className="staff-actions staff-return">
          <button type="button" className="staff-button staff-button--primary" onClick={onReturn}>
            <ArrowLeft size={17} aria-hidden="true" />{returnLabel}
          </button>
        </div>
      </section>
      {result.post_close_questions.length > 0 && <section className="staff-surface staff-post-questions">
        <h2>Дополнения для коллег</h2>
        <p className="staff-muted">Поможет при повторе · необязательно</p>
        <Feedback text={error} />
        {saved ? <p className="staff-delivery" data-tone="done" role="status"><CircleCheck size={17} aria-hidden="true" />Ответы сохранены</p>
          : <form className="staff-form" onSubmit={(event) => void submit(event)}>
            {result.post_close_questions.map(({ id, question }) => (
              <div key={id}>
                <label htmlFor={`staff-post-${id}`}>{question}</label>
                <div className="staff-voice-field">
                  <textarea id={`staff-post-${id}`} rows={2} maxLength={4000} value={values[id] ?? ""} disabled={pending}
                    onChange={(event) => setValues((previous) => ({ ...previous, [id]: event.target.value }))} />
                  <VoiceInput label={`Продиктовать ответ. ${question}`} disabled={pending}
                    onTranscript={(text) => setValues((previous) => ({ ...previous, [id]: appendSpeech(previous[id] ?? "", text, 4000) }))} />
                </div>
              </div>
            ))}
            <div className="staff-actions">
              <button type="submit" className="staff-button" disabled={!answers.length || pending}>
                {pending ? "Сохраняем…" : "Сохранить ответы"}
              </button>
            </div>
          </form>}
      </section>}
    </div>
  );
}
