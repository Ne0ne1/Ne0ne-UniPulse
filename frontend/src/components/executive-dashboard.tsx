"use client";

import { Database, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Text, Tooltip, XAxis, YAxis } from "recharts";
import { api, errorMessage } from "@/lib/api";
import { authorRoleLabels, channelLabels, intentLabels, modeLabels as providerLabels, priorityLabels, statusLabels } from "@/lib/labels";
import type { AnalyticsAnswer, DepartmentIn, ExecutiveAnalytics, IncidentStatus, IntentType, PriorityLevel } from "@/lib/types";

const channelAndRoleQuestion = "Через какие каналы и от каких ролей поступают обращения?";
const modeLabels = { ...providerLabels, local_fallback: "Оффлайн-аналитик" };

const questions = [
  "Какие есть CRITICAL сигналы безопасности?",
  "Какие корпуса дают больше всего обращений?",
  "Что происходит в аудитории 3-21 и были ли рецидивы?",
  "Динамика обращений по дням за ноябрь и декабрь",
  channelAndRoleQuestion,
];

const campusBuildings = [
  "Учебный корпус №1, ул. А. Шерипова, 32",
  "Учебный корпус №2, ул. А. Шерипова, 32",
  "Учебный корпус, б-р Дудаева, 17",
  "Общежитие, ул. Льва Яшина, 31",
  "Столовая, б-р Дудаева, 17",
  "Пищеблок, ул. Субры Кишиевой (Киевская), 33",
  "Библиотека, ул. А. Шерипова, 32",
];

const metrics = {
  safety_critical_incidents: "Сигналы безопасности и ЧП",
  recurring_waves: "Системные рецидивы",
  reopened_incidents: "Переоткрытые проблемы",
  total_incidents: "Всего проблем",
  total_appeals: "Всего обращений",
  outbox_emails: "Отправлено писем",
} as const;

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
  day: "Дата",
  channel: "Канал поступления",
  author_role: "Роль заявителя",
  room: "Аудитория",
  recurring_waves: "Повторных волн",
  is_recurring_wave: "Повторная волна",
  route_is_conditional: "Условный маршрут",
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
  if (column === "day") return dayLabel(String(value));
  if (column === "channel") return channelLabels[value] ?? value;
  if (column === "author_role") return authorRoleLabels[value] ?? value;
  if (column === "is_recurring_wave" || column === "route_is_conditional") return Number(value) === 1 ? "Да" : "Нет";
  return value;
}

function dayLabel(day: string) {
  const [year, month, date] = day.split("-");
  return year && month && date ? `${date}.${month}` : day;
}

function CountsChart({ title, data, showCritical = false, wideLabels = false }: {
  title: string;
  data: { label: string; incidents: number; appeals: number; critical?: number }[];
  showCritical?: boolean;
  wideLabels?: boolean;
}) {
  return (
    <section className="panel analytics-panel">
      <h2>{title}</h2>
      <div className={wideLabels ? "analytics-chart-scroll" : undefined}>
      <div className={`analytics-chart ${wideLabels ? "analytics-chart-wide" : ""}`} style={{ height: Math.max(220, data.length * (showCritical ? 46 : 38) + 52) }}>
        <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: wideLabels ? 560 : 400, height: 220 }}>
          <BarChart data={data} layout="vertical" barGap={2} margin={{ top: 6, right: 12, bottom: 4 }}>
            <CartesianGrid horizontal={false} stroke="#dce7e4" strokeDasharray="3 4" />
            <YAxis type="category" dataKey="label" width={wideLabels ? 280 : 140} interval={0} tickLine={false} axisLine={false}
              tick={({ x, y, payload }) => (
                <Text x={x} y={y} width={wideLabels ? 264 : 125} verticalAnchor="middle" textAnchor="end" fill="#365953" fontSize={12}>{payload.value}</Text>
              )} />
            <XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} fontSize={11} />
            <Tooltip />
            <Legend />
            <Bar dataKey="appeals" name="Обращения" fill="#0F8A7E" radius={[0, 4, 4, 0]} maxBarSize={12} />
            <Bar dataKey="incidents" name="Проблемы" fill="#57B8D7" radius={[0, 4, 4, 0]} maxBarSize={12} />
            {showCritical && <Bar dataKey="critical" name="CRITICAL" fill="#B91C1C" radius={[0, 4, 4, 0]} maxBarSize={12} />}
          </BarChart>
        </ResponsiveContainer>
      </div>
      </div>
    </section>
  );
}

function DailyChart({ data }: { data: ExecutiveAnalytics["by_day"] }) {
  return (
    <section className="panel analytics-panel">
      <div className="section-heading">
        <h2>Динамика обращений по дням</h2>
        {data.length > 0 && <span className="badge neutral">{dayLabel(data[0].day)} – {dayLabel(data[data.length - 1].day)}</span>}
      </div>
      <div className="analytics-chart daily-chart">
        <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 520, height: 230 }}>
          <LineChart data={data} margin={{ top: 10, right: 20, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="#dce7e4" strokeDasharray="3 4" />
            <XAxis dataKey="day" tickFormatter={dayLabel} tickLine={false} axisLine={false} fontSize={11} minTickGap={12} />
            <YAxis allowDecimals={false} tickLine={false} axisLine={false} fontSize={11} width={36} />
            <Tooltip labelFormatter={(day) => dayLabel(String(day))} />
            <Line type="linear" dataKey="appeals" name="Обращения" stroke="#0f8a7e" strokeWidth={2.5}
              dot={{ r: 3 }} activeDot={{ r: 5 }} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function AppealBreakdown({ title, data }: { title: string; data: { label: string; appeals: number }[] }) {
  return (
    <section className="panel analytics-panel">
      <h2>{title}</h2>
      <div className="analytics-chart" style={{ height: Math.max(126, data.length * 33 + 34) }}>
        <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 380, height: 170 }}>
          <BarChart data={data} layout="vertical" margin={{ right: 16 }}>
            <XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} fontSize={11} />
            <YAxis type="category" dataKey="label" width={135} interval={0} tickLine={false} axisLine={false} fontSize={11} />
            <Tooltip />
            <Bar dataKey="appeals" name="Обращения" fill="#0f8a7e" radius={[0, 4, 4, 0]} maxBarSize={16} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function TopRooms({ rooms }: { rooms: ExecutiveAnalytics["top_rooms"] }) {
  return (
    <section className="panel analytics-panel">
      <h2>Топ проблемных аудиторий ЧГУ</h2>
      {rooms.length > 0 ? <div className="analytics-table-scroll">
        <table className="analytics-table">
          <thead><tr><th scope="col">Аудитория и корпус</th><th scope="col">Проблем</th><th scope="col">Обращений</th></tr></thead>
          <tbody>{rooms.map(({ building, room, incidents, appeals, recurring }) => (
            <tr key={JSON.stringify([building, room])}>
              <th scope="row">
                Ауд. {room} {recurring > 0 && <span className="badge recurrence" title={`Повторных волн: ${recurring}`}>↻ Рецидив</span>}
                <small className="room-building">{building || "Корпус не указан"}</small>
              </th>
              <td>{incidents}</td><td>{appeals}</td>
            </tr>
          ))}</tbody>
        </table>
      </div> : <p className="muted">Аудитории в обращениях не указаны.</p>}
    </section>
  );
}

function SqlAnalyst() {
  const [question, setQuestion] = useState("");
  const [answers, setAnswers] = useState<AnalyticsAnswer[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function ask(input: string) {
    const value = input.trim();
    if (busy || value.length < 3) return;
    setQuestion(value);
    setBusy(true);
    setAnswers([]);
    setError("");
    try {
      const queries = value === channelAndRoleQuestion
        ? [value, "От каких ролей поступают обращения?"]
        : [value];
      setAnswers(await Promise.all(queries.map((query) => api.askAnalytics(query))));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel analytics-panel">
      <h2 className="analytics-heading-icon"><Database size={20} /> ИИ-советник ректората</h2>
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
      {answers.map((answer) => (
        <div className="analytics-result" key={answer.question}>
          <div className="analytics-answer-heading">
            <p role="status">{answer.answer_summary}</p>
            <span className="analytics-mode" data-mode={answer.llm_mode}>{modeLabels[answer.llm_mode]}</span>
          </div>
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
      ))}
    </section>
  );
}

export function ExecutiveDashboard({ revision, departments }: {
  revision: number;
  importing?: boolean;
  departments: DepartmentIn[];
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
  const zeroCounts = { incidents: 0, appeals: 0, critical: 0 };
  const buildings = new Map(data?.by_building.map((row) => [row.building, row]));
  for (const building of campusBuildings) {
    if (!buildings.has(building)) buildings.set(building, { building, ...zeroCounts });
  }
  const unitCounts = new Map<string, ExecutiveAnalytics["by_department"][number]>();
  for (const row of data?.by_department ?? []) {
    const previous = unitCounts.get(row.department_id) ?? zeroCounts;
    unitCounts.set(row.department_id, {
      ...row,
      incidents: previous.incidents + row.incidents,
      appeals: previous.appeals + row.appeals,
      critical: previous.critical + row.critical,
    });
  }
  for (const { id, name } of departments) {
    unitCounts.set(id, { ...(unitCounts.get(id) ?? zeroCounts), department_id: id, department_name: name });
  }

  return (
    <main className="frame main-content analytics-page rector-dashboard">
      <div className="workspace-title">
        <div>
          <h1>Ректорат ЧГУ</h1>
          <p>Стратегическая картина: безопасность, аварийные корпуса, системные рецидивы и эффективность подразделений</p>
        </div>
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
                <dt>{metrics[key]}</dt><dd>{data.totals[key] ?? "—"}</dd>
              </div>
            ))}
          </dl>
          {data.totals.total_appeals > 0 && (
            <>
              <div className="analytics-grid">
                <DailyChart data={data.by_day ?? []} />
                <TopRooms rooms={data.top_rooms ?? []} />
                <AppealBreakdown title="Каналы поступления"
                  data={(data.by_channel ?? []).map((row) => ({ ...row, label: channelLabels[row.channel] ?? row.channel }))} />
                <AppealBreakdown title="Роли заявителей"
                  data={(data.by_author_role ?? []).map((row) => ({ ...row, label: authorRoleLabels[row.author_role] ?? row.author_role }))} />
                <CountsChart title="Обращения и проблемы по категориям"
                  data={data.by_category.map((row) => ({ ...row, label: row.category }))} />
                <section className="panel analytics-panel">
                  <h2>Типы обращений</h2>
                  <ul className="analytics-breakdown">
                    {(Object.keys(intentLabels) as IntentType[]).map((intent) => (
                      <li key={intent}><span>{intentLabels[intent]}</span>
                        <strong>{data.by_intent.find((row) => row.intent_type === intent)?.appeals ?? 0}</strong></li>
                    ))}
                  </ul>
                </section>
                <CountsChart title="Объекты ЧГУ" showCritical wideLabels
                  data={[...buildings.values()].map((row) => ({ ...row, label: row.building }))} />
                <CountsChart title="Нагрузка на подразделения ЧГУ" showCritical wideLabels
                  data={[...unitCounts.values()].map((row) => ({ ...row, label: `${row.department_id} · ${row.department_name}` }))} />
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
