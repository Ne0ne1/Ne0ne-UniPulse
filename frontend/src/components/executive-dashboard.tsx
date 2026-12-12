"use client";

import { ArrowUp, ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api, errorMessage } from "@/lib/api";
import type { AnalyticsAnswer, DepartmentIn, ExecutiveAnalytics } from "@/lib/types";
import { Feedback, Loading } from "./staff/ui";
import { AiWorking, appendSpeech, VoiceInput } from "./staff/voice-input";

type Overview = ExecutiveAnalytics & {
  totals: ExecutiveAnalytics["totals"] & {
    completed_incidents?: number;
    critical_incidents?: number;
    ai_resolutions?: number;
  };
};
type Reply = AnalyticsAnswer & { model?: string };
type Turn = { id: number; question: string; reply?: Reply; error?: string };

const numberFormat = new Intl.NumberFormat("ru-RU");

function Metrics({ totals }: { totals: Overview["totals"] }) {
  const values = [
    { label: "Всего обращений", value: totals.total_appeals },
    { label: "Выявлено дел", value: totals.total_incidents },
    { label: "Выполнено", value: totals.completed_incidents },
    { label: "Решено ИИ без заявки", value: totals.ai_resolutions },
  ];

  return <dl className="staff-analytics-metrics">
    {values.map(({ label, value }) => <div key={label}>
      <dt>{label}</dt><dd>{value === undefined ? "—" : numberFormat.format(value)}</dd>
    </div>)}
  </dl>;
}

function DepartmentChart({ data }: { data: Overview["by_department"] }) {
  const rows = [...data].sort((a, b) => b.incidents - a.incidents).slice(0, 4);
  const max = rows[0]?.incidents ?? 0;
  return <section className="staff-analytics-chart" aria-labelledby="staff-analytics-chart-title">
    <h2 id="staff-analytics-chart-title">Дела по подразделениям</h2>
    {max > 0 ? <ul>
      {rows.map((entry) => <li key={entry.department_id}>
        <span>{entry.department_name}</span>
        <span className="staff-chart-track" aria-hidden="true">
          <span style={{ width: `${entry.incidents / max * 100}%` }} />
        </span>
        <strong>{numberFormat.format(entry.incidents)}</strong>
      </li>)}
    </ul> : <p className="staff-muted">Пока нет дел для сравнения.</p>}
  </section>;
}

function ReplyDetails({ reply }: { reply: Reply }) {
  return <details className="staff-analytics-disclosure">
    <summary>Показать SQL и таблицу <ChevronDown size={15} aria-hidden="true" /></summary>
    <pre><code>{reply.sql}</code></pre>
    <div className="staff-analytics-table-scroll">
      <table>
        <caption className="sr-only">Результаты запроса</caption>
        <thead><tr>{reply.columns.map((column, index) => <th key={index} scope="col">{column}</th>)}</tr></thead>
        <tbody>
          {reply.rows.map((row, index) => <tr key={index}>
            {row.map((cell, cellIndex) => <td key={cellIndex}>{cell ?? "—"}</td>)}
          </tr>)}
          {reply.rows.length === 0 && <tr><td colSpan={Math.max(1, reply.columns.length)}>Совпадений нет.</td></tr>}
        </tbody>
      </table>
    </div>
  </details>;
}

function AnalystChat() {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [pending, setPending] = useState(false);
  const lock = useRef(false);
  const sequence = useRef(0);

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = question.trim();
    if (lock.current || text.length < 3) return;
    lock.current = true;
    setPending(true);
    setQuestion("");
    const id = ++sequence.current;
    setTurns((previous) => [...previous, { id, question: text }]);

    try {
      const reply: Reply = await api.askAnalytics(text);
      setTurns((previous) => previous.map((turn) => turn.id === id ? { ...turn, reply } : turn));
    } catch (failure) {
      setTurns((previous) => previous.map((turn) => turn.id === id ? { ...turn, error: errorMessage(failure) } : turn));
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  return <section className="staff-analyst" aria-labelledby="staff-analyst-title">
    <div className="staff-analyst-intro">
      <h2 id="staff-analyst-title">Спросить аналитика</h2>
      <p>Задайте вопрос о делах, подразделениях или корпусах ЧГУ.</p>
    </div>
    {turns.length > 0 && <ol className="staff-analyst-chat" aria-live="polite">
      {turns.map(({ id, question, reply, error }) => <li key={id}>
        <p className="staff-analyst-question">{question}</p>
        {error && <Feedback text={error} />}
        {!reply && !error && <AiWorking />}
        {reply && <>
          {reply.sql && <p className="staff-analyst-source">
            {reply.llm_mode === "ollama"
              ? ["Локальный ИИ", reply.model].filter(Boolean).join(" · ")
              : "Сводка по данным ЧГУ"}
          </p>}
          <p className="staff-analyst-answer">{reply.answer_summary}</p>
          {reply.sql && <ReplyDetails reply={reply} />}
        </>}
      </li>)}
    </ol>}
    <form className="staff-analyst-form" onSubmit={(event) => void ask(event)}>
      <div className="staff-voice-field">
        <input aria-label="Вопрос для аналитика ИИ" value={question} onChange={(event) => setQuestion(event.target.value)}
          placeholder="Сколько дел завершили в отделе капремонта?" maxLength={1000} />
        <VoiceInput label="Продиктовать вопрос аналитику" disabled={pending}
          onTranscript={(text) => setQuestion((current) => appendSpeech(current, text, 1000))} />
      </div>
      <button type="submit" className="staff-button staff-button--primary" disabled={pending || question.trim().length < 3}>
        Задать вопрос <ArrowUp size={16} aria-hidden="true" />
      </button>
    </form>
  </section>;
}

export function ExecutiveDashboard({ revision, embedded = false }: {
  revision: number;
  importing?: boolean;
  departments: Pick<DepartmentIn, "id" | "name">[];
  embedded?: boolean;
}) {
  const [overview, setOverview] = useState<Overview>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void api.executiveAnalytics(signal).then((data: Overview) => {
      if (!signal.aborted) {
        setOverview(data);
        setError("");
      }
    }, (failure: unknown) => {
      if (!signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [revision, attempt]);

  const Container = embedded ? "section" : "main";
  return <Container className={`staff-ai-dashboard${embedded ? "" : " frame main-content"}`}>
    <header className="staff-analytics-heading">
      <h1>Аналитика ИИ</h1>
      <p>Сводка по ЧГУ</p>
    </header>
    {error && <Feedback text={error} retry={() => setAttempt((value) => value + 1)} />}
    {!overview && !error && <Loading label="Загружаем показатели…" />}
    {overview && <div className="staff-surface staff-analytics-overview"><Metrics totals={overview.totals} /><DepartmentChart data={overview.by_department} /></div>}
    <AnalystChat />
  </Container>;
}
