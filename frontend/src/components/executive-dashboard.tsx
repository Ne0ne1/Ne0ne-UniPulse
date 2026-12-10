"use client";

import { Database, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, errorMessage } from "@/lib/api";
import { intentLabels, modeLabels, priorityLabels, statusLabels } from "@/lib/labels";
import type { AnalyticsAnswer, ExecutiveAnalytics, IncidentStatus, IntentType, PriorityLevel } from "@/lib/types";

const questions = [
  "Какие проблемы повторились после Решено?",
  "Какие корпуса дают больше всего обращений?",
  "Сравнить FAQ, задержки процессов и реальные сбои",
  "Нагрузка и критические проблемы по подразделениям",
];

const metrics = {
  total_appeals: "Обращения",
  total_incidents: "Проблемы",
  grouped_incidents: "Группы обращений",
  safety_critical_incidents: "Сигналы безопасности",
  disputed_incidents: "Проблемы со спорными связями",
  reopened_incidents: "Переоткрытые проблемы",
  confirmed_incidents: "Подтверждённые проблемы",
  outbox_emails: "Письма в журнале",
  sla_escalations: "Эскалации по SLA",
} satisfies Record<keyof ExecutiveAnalytics["totals"], string>;

const columnLabels: Record<string, string> = {
  incident_id: "№ проблемы",
  incident_label: "Проблема",
  category: "Категория",
  priority: "Приоритет",
  status: "Статус",
  reopen_count: "Переоткрытий",
  appeal_count: "Обращений",
  building: "Корпус",
  incidents: "Проблем",
  appeals: "Обращений",
  critical: "CRITICAL",
  department_id: "Код подразделения",
  department_name: "Подразделение",
  intent_type: "Тип",
  metric: "Показатель",
  total: "Количество",
};

const slaLabels: Record<string, string> = {
  sla_escalation: "Эскалации по SLA",
  email_sla_breach: "Письма о нарушении SLA",
  email_manual: "Письма по инициативе сотрудника",
  email_escalate: "Письма при повышении приоритета",
  email_route: "Письма при маршрутизации",
};

function cellLabel(column: string, value: string | number | null) {
  if (value === null) return "—";
  if (column === "intent_type") return intentLabels[value as IntentType] ?? value;
  if (column === "status") return statusLabels[value as IncidentStatus] ?? value;
  if (column === "priority") return priorityLabels[value as PriorityLevel] ?? value;
  if (column === "metric") return slaLabels[value] ?? value;
  return value;
}

function CountsChart({ title, data, showCritical = false }: {
  title: string;
  data: { label: string; incidents: number; appeals: number; critical?: number }[];
  showCritical?: boolean;
}) {
  return (
    <section className="panel analytics-panel">
      <h2>{title}</h2>
      <div className="analytics-chart" style={{ height: Math.max(220, data.length * (showCritical ? 45 : 38) + 52) }}>
        <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 400, height: 220 }}>
          <BarChart data={data} layout="vertical" barGap={2} margin={{ top: 6, right: 12, bottom: 4 }}>
            <CartesianGrid horizontal={false} stroke="#dce7e4" strokeDasharray="3 4" />
            <YAxis type="category" dataKey="label" width={140} interval={0} tickLine={false} axisLine={false} fontSize={11}
              tickFormatter={(value: string) => value.length > 23 ? value.slice(0, 22) + "…" : value} />
            <XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} fontSize={11} />
            <Tooltip />
            <Legend />
            <Bar dataKey="appeals" name="Обращения" fill="#0F8A7E" radius={[0, 4, 4, 0]} maxBarSize={12} />
            <Bar dataKey="incidents" name="Проблемы" fill="#57B8D7" radius={[0, 4, 4, 0]} maxBarSize={12} />
            {showCritical && <Bar dataKey="critical" name="CRITICAL" fill="#B91C1C" radius={[0, 4, 4, 0]} maxBarSize={12} />}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function SqlAnalyst() {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<AnalyticsAnswer>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function ask(input: string) {
    const value = input.trim();
    if (busy || value.length < 3) return;
    setQuestion(value);
    setBusy(true);
    setAnswer(undefined);
    setError("");
    try {
      setAnswer(await api.askAnalytics(value));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel analytics-panel">
      <div className="section-heading">
        <h2 className="analytics-heading-icon"><Database size={20} /> SQL ИИ-Аналитик</h2>
        {answer && <span className="queue-count">{modeLabels[answer.llm_mode]}</span>}
      </div>
      <div className="analytics-presets">
        {questions.map((preset) => (
          <button key={preset} type="button" className="button demo" disabled={busy} onClick={() => void ask(preset)}>
            {preset}
          </button>
        ))}
      </div>
      <form className="analytics-question" onSubmit={(event) => {
        event.preventDefault();
        void ask(question);
      }}>
        <input aria-label="Вопрос для SQL ИИ-Аналитика" className="widget-field" placeholder="Например, сколько эскалаций по SLA?"
          value={question} onChange={(event) => setQuestion(event.target.value)} maxLength={1000} disabled={busy} />
        <button type="submit" className="button primary" disabled={busy || question.trim().length < 3}>
          <Search size={16} /> Спросить
        </button>
      </form>
      {busy && <p role="status">Выполняем запрос…</p>}
      {error && <p className="error-bar" role="alert">{error}</p>}
      {answer && (
        <div className="analytics-result">
          <p role="status">{answer.answer_summary}</p>
          <div className="analytics-table-scroll">
            <table className="analytics-table">
              <caption className="sr-only">Результаты запроса</caption>
              <thead><tr>{answer.columns.map((column) => <th key={column} scope="col">{columnLabels[column] ?? column}</th>)}</tr></thead>
              <tbody>
                {answer.rows.map((row, index) => (
                  <tr key={index}>{row.map((value, cell) => <td key={cell}>{cellLabel(answer.columns[cell], value)}</td>)}</tr>
                ))}
                {!answer.row_count && <tr><td colSpan={answer.columns.length}>Данных по запросу нет.</td></tr>}
              </tbody>
            </table>
          </div>
          <details className="analytics-sql">
            <summary>Показать read-only SQL</summary>
            <pre><code>{answer.sql}</code></pre>
          </details>
        </div>
      )}
    </section>
  );
}

export function ExecutiveDashboard({ revision, importing, onImportDemo }: {
  revision: number;
  importing: boolean;
  onImportDemo: () => void;
}) {
  const [snapshot, setSnapshot] = useState<{
    revision: number;
    data?: ExecutiveAnalytics;
    error?: string;
  }>();
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void api.executiveAnalytics(signal).then((data) => {
      if (!signal.aborted) setSnapshot({ revision, data });
    }, (failure: unknown) => {
      if (!signal.aborted) setSnapshot({ revision, error: errorMessage(failure) });
    });
    return () => controller.abort();
  }, [revision, retry]);

  const data = snapshot?.revision === revision ? snapshot.data : undefined;
  const error = snapshot?.revision === revision ? snapshot.error : undefined;

  return (
    <main className="frame main-content analytics-page">
      <div className="workspace-title">
        <div><h1>Дашборд руководства</h1><p>Обращения, нагрузка и повторные проблемы ЧГУ</p></div>
        {data?.totals.total_appeals === 0 && (
          <button type="button" className="button primary" disabled={importing} onClick={onImportDemo}>
            {importing ? "Импортируем…" : "Загрузить Демо 350"}
          </button>
        )}
      </div>
      {error && (
        <div className="error-bar" role="alert">{error}
          <button type="button" className="button" onClick={() => { setSnapshot(undefined); setRetry(retry + 1); }}>Повторить</button>
        </div>
      )}
      {!data && !error && <p role="status">Загружаем показатели…</p>}
      {data && (
        <>
          <dl className="analytics-metrics">
            {(Object.keys(metrics) as (keyof typeof metrics)[]).map((key) => (
              <div key={key} className="metric analytics-metric">
                <dt>{metrics[key]}</dt><dd>{data.totals[key]}</dd>
              </div>
            ))}
          </dl>
          {data.totals.total_appeals > 0 && (
            <>
              <div className="analytics-grid">
                <CountsChart title="Обращения и проблемы по категориям"
                  data={data.by_category.map((row) => ({ ...row, label: row.category }))} />
                <CountsChart title="Нагрузка на подразделения ЧГУ" showCritical
                  data={data.by_department.map((row) => ({ ...row, label: row.department_name }))} />
              </div>
              <div className="analytics-grid">
                <section className="panel analytics-panel">
                  <h2>Проблемные корпуса</h2>
                  <ul className="analytics-breakdown">
                    {data.by_building.map((row) => <li key={row.building}><span>{row.building}</span><strong>{row.appeals}</strong></li>)}
                  </ul>
                  {!data.by_building.length && <p className="muted">Корпуса в обращениях не указаны.</p>}
                </section>
                <section className="panel analytics-panel">
                  <h2>Типы обращений</h2>
                  <ul className="analytics-breakdown">
                    {(Object.keys(intentLabels) as IntentType[]).map((intent) => (
                      <li key={intent}><span>{intentLabels[intent]}</span>
                        <strong>{data.by_intent.find((row) => row.intent_type === intent)?.appeals ?? 0}</strong></li>
                    ))}
                  </ul>
                </section>
              </div>
              <section className="panel analytics-panel">
                <h2>Повторные и переоткрытые проблемы</h2>
                {data.recurring.length > 0 ? (
                  <div className="analytics-table-scroll">
                    <table className="analytics-table">
                      <thead><tr>
                        <th scope="col">Проблема</th><th scope="col">Статус</th>
                        <th scope="col">Обращений</th><th scope="col">Переоткрытий</th>
                      </tr></thead>
                      <tbody>
                        {data.recurring.map((row) => <tr key={row.incident_id}>
                          <td>{row.title}</td><td>{statusLabels[row.status]}</td>
                          <td>{row.appeal_count}</td><td>{row.reopen_count}</td>
                        </tr>)}
                      </tbody>
                    </table>
                  </div>
                ) : <p className="muted">Нет переоткрытых проблем или групп из трёх и более обращений.</p>}
              </section>
            </>
          )}
        </>
      )}
      <SqlAnalyst key={revision} />
    </main>
  );
}
