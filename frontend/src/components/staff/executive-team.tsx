import { ArrowUpRight } from "lucide-react";
import { useCallback } from "react";
import type { CaseQuery, EmployeeContribution, Period, StaffClient, TeamMetrics, TeamOverview } from "@/lib/staff-api";
import { Back, CaseList, Empty, Feedback, Loading, resolutionDuration, resolutionPercent } from "./ui";
import { useStaffResource } from "./workspace-state";

const periodLabels: Record<Period, string> = { "7d": "7 дней", "30d": "30 дней", all: "Всё время" };

const levelLabels = {
  institutes: "Институты и кампус",
  directions: "Направления",
  departments: "Службы",
};

const historicalSuffix = " (демо)";

function EmployeeName({ name }: { name: string }) {
  const historical = name.endsWith(historicalSuffix);
  return <strong title={historical ? "Вымышленный сотрудник в учебной истории" : undefined}>
    {historical ? name.slice(0, -historicalSuffix.length) : name}
  </strong>;
}

function UnitFigures({ unit }: { unit: TeamMetrics }) {
  const values = [
    ["Поступило", unit.incoming_count],
    ["Решено", unit.completed_count],
    ["В работе", unit.open_count],
    ["Среднее время", resolutionDuration(unit.average_resolution_minutes)],
    ["Доля решённых", resolutionPercent(unit.resolution_rate)],
    ["Без повторов", resolutionPercent(unit.no_recurrence_rate)],
  ];
  return <dl className="staff-unit-figures">
    {values.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
  </dl>;
}

function ComplexitySummary({ unit }: { unit: TeamMetrics }) {
  const { high, medium, low, unrated } = unit.by_complexity;
  if (!unit.completed_count) return null;
  return <dl className="staff-complexity-summary" aria-label="Сложность завершённых дел">
    <div><dt>Высокая</dt><dd>{high}</dd></div>
    <div><dt>Средняя</dt><dd>{medium}</dd></div>
    <div><dt>Низкая</dt><dd>{low}</dd></div>
    {unrated > 0 && <div><dt>Не оценена</dt><dd>{unrated}</dd></div>}
  </dl>;
}

function Recognition({ team }: { team: TeamOverview }) {
  const { most_completed: volume, most_completed_hard: difficult, fastest_employee: fastest } = team;
  if (!volume && !difficult && !fastest) return null;
  const includesHistory = [volume, difficult, fastest].some((entry) => entry?.employee_name.endsWith(historicalSuffix));
  return <section className="staff-surface staff-recognition" aria-labelledby="staff-recognition">
    <h2 id="staff-recognition">Отметить за период</h2>
    {includesHistory && <p className="staff-organization-note">Включены записи из учебной истории.</p>}
    <dl>
      {volume && <div><dt>Больше всего решено</dt><dd><EmployeeName name={volume.employee_name} /><span>{volume.count} завершено</span></dd></div>}
      {difficult && <div><dt>Сложные задачи</dt><dd><EmployeeName name={difficult.employee_name} /><span>{difficult.count} завершено</span></dd></div>}
      {fastest && <div><dt>Быстрее всех</dt><dd><EmployeeName name={fastest.employee_name} />
        <span>{resolutionDuration(fastest.average_resolution_minutes)} в среднем</span></dd></div>}
    </dl>
  </section>;
}

function CampusStatus({ rate, baseline }: { rate: number | null; baseline: number | null }) {
  if (rate === null || baseline === null || rate === baseline) return null;
  return <p className="staff-campus-status" data-above={rate > baseline}>
    <span aria-hidden="true" />
    {rate > baseline ? "Доля решённых выше средней по ЧГУ" : "Требует внимания · доля решённых ниже средней по ЧГУ"}
  </p>;
}

export type TeamSelection = { unitId?: string; category?: string; employeeKey?: string };

type CaseListContext = {
  period: Period;
  api: StaffClient;
  revision: number;
  onOpen: (id: number) => void;
};

function ExecutiveCases({ query, label, labelId, api, revision, onOpen }: Omit<CaseListContext, "period"> & {
  query: CaseQuery;
  label: string;
  labelId?: string;
}) {
  const key = JSON.stringify(query);
  const load = useCallback((signal: AbortSignal) =>
    api.executiveCases(JSON.parse(key) as CaseQuery, signal), [api, key]);
  const { data, error, retry } = useStaffResource(key, revision, load);
  return <section className="staff-topic-cases" aria-labelledby={labelId} aria-label={labelId ? undefined : label}>
    {error && <Feedback text={error} retry={retry} />}
    {!data && !error && <Loading label="Загружаем дела…" />}
    {data && (data.length
      ? <CaseList items={data} onOpen={onOpen} />
      : <Empty>За этот период дел нет.</Empty>)}
  </section>;
}

function Employees({ title, employees, selectedKey, onSelect, context, departments, top }: {
  title: string;
  employees: EmployeeContribution[];
  selectedKey?: string;
  onSelect: (key?: string) => void;
  context: CaseListContext;
  departments?: Map<string, string>;
  top?: boolean;
}) {
  const sorted = [...employees].sort((a, b) =>
    b.completed_count - a.completed_count
    || b.completed_hard_count - a.completed_hard_count
    || (a.average_resolution_minutes ?? 1e9) - (b.average_resolution_minutes ?? 1e9)
    || a.name.localeCompare(b.name, "ru"),
  );
  const visible = top ? sorted.filter((employee) => employee.completed_count > 0).slice(0, 5) : sorted;
  return <section className="staff-surface staff-section staff-employees" aria-labelledby="staff-employees">
    <h2 id="staff-employees">{title}</h2>
    {visible.some(({ name }) => name.endsWith(historicalSuffix))
      && <p className="staff-organization-note">Включены записи из учебной истории.</p>}
    {visible.length > 0 ? <>
      <div className="staff-employee-columns" aria-hidden="true">
        <span>Сотрудник</span><span>Решено (из них сложных)</span><span>В работе</span><span>Среднее время</span><span>Без повторов</span>
      </div>
      <ul className="staff-employee-list">
        {visible.map((employee) => {
          const key = `${employee.employee_id}:${employee.department_id}`;
          const expanded = key === selectedKey;
          const displayName = employee.name.endsWith(historicalSuffix)
            ? employee.name.slice(0, -historicalSuffix.length) : employee.name;
          return <li key={key}>
            <button type="button" className="staff-employee-row" aria-expanded={expanded}
              onClick={() => onSelect(expanded ? undefined : key)}>
              <span className="staff-employee-name"><EmployeeName name={employee.name} />
                {departments?.get(employee.department_id) && <small>{departments.get(employee.department_id)}</small>}
              </span>
              <span><small>Решено</small><b>{employee.completed_count}</b>
                <span className="staff-employee-hard"> · {employee.completed_hard_count} сложн.</span>
              </span>
              <span><small>В работе</small><b>{employee.active_count}</b></span>
              <span><small>Среднее время</small><b>{resolutionDuration(employee.average_resolution_minutes)}</b></span>
              <span><small>Без повторов</small><b>{resolutionPercent(employee.no_recurrence_rate)}</b></span>
              <ArrowUpRight size={16} aria-hidden="true" />
            </button>
            {expanded && <ExecutiveCases query={{ period: context.period, ids: employee.case_ids }}
              label={`Дела сотрудника ${displayName}`} api={context.api} revision={context.revision} onOpen={context.onOpen} />}
          </li>;
        })}
      </ul>
    </> : <Empty>За этот период дел у сотрудников нет.</Empty>}
  </section>;
}

export function ExecutiveTeam({ result, period, onPeriod, title, api, revision, onOpen, selection, onSelect }: {
  result?: TeamOverview;
  period: Period;
  onPeriod: (period: Period) => void;
  title: string;
  api: StaffClient;
  revision: number;
  onOpen: (id: number) => void;
  selection?: TeamSelection;
  onSelect: (selection?: TeamSelection) => void;
}) {
  const unit = result?.units.find((item) => item.id === selection?.unitId);
  const selectedTopic = selection?.category;
  const employeesVisible = result?.hierarchy_level !== "institutes";
  const isDirection = result?.hierarchy_level === "directions";
  const context = { period, api, revision, onOpen };

  function selectEmployee(employeeKey?: string) {
    onSelect({ ...selection, employeeKey });
  }

  function openUnit(unitId: string) {
    onSelect({ unitId });
    window.scrollTo({ top: 0 });
  }

  return <>
    {selection?.unitId && <Back onClick={() => onSelect(undefined)}>К обзору</Back>}
    <div className="staff-heading staff-heading--team">
      <div>
        {unit && result && <p className="staff-heading-note">{isDirection ? title : levelLabels[result.hierarchy_level]}</p>}
        <h1>{unit?.name ?? title}</h1>
      </div>
      <div className="staff-periods" role="group" aria-label="Период">
        {(["7d", "30d", "all"] as const).map((value) => <button key={value} type="button" onClick={() => onPeriod(value)} aria-pressed={period === value}>{periodLabels[value]}</button>)}
      </div>
    </div>

    {result && !unit && <div className="staff-team-summary">
      <section className="staff-surface" aria-label={isDirection ? "Сводка по направлению" : "Общая сводка"}>
        <UnitFigures unit={result} /><ComplexitySummary unit={result} />
        {isDirection && <p className="staff-organization-note">Состав служб задаётся оргструктурой ЧГУ.</p>}
      </section>
      <Recognition team={result} />
    </div>}

    {result && !unit && isDirection && <div className="staff-direction">
      <section className="staff-surface staff-direction-services" aria-labelledby="staff-direction-services">
        <h2 id="staff-direction-services">Службы направления</h2>
        <ul className="staff-service-rows">
          {result.units.map((entry) => <li key={entry.id}>
            <button type="button" className="staff-service-row" onClick={() => openUnit(entry.id)}>
              <strong>{entry.name}</strong>
              <span className="staff-service-metrics">
                <span><small>Поступило</small><b>{entry.incoming_count}</b></span>
                <span><small>Решено</small><b>{entry.completed_count}</b></span>
                <span><small>В работе</small><b>{entry.open_count}</b></span>
                <span><small>Доля решённых</small><b>{resolutionPercent(entry.resolution_rate)}</b></span>
              </span>
              <ArrowUpRight size={17} aria-hidden="true" />
            </button>
          </li>)}
        </ul>
      </section>
      <Employees title="Исполнители направления" employees={result.by_employee} selectedKey={selection?.employeeKey}
        onSelect={selectEmployee} context={context} departments={new Map(result.units.map((entry) => [entry.id, entry.name]))} />
    </div>}

    {result && !unit && !isDirection && <ul className="staff-unit-grid">
      {result.units.map((entry) => <li className="staff-surface staff-unit-card" key={entry.id}>
        <button type="button" className="staff-unit-link" onClick={() => openUnit(entry.id)}>
          <span>{entry.name}</span><ArrowUpRight size={17} aria-hidden="true" />
        </button>
        {result.hierarchy_level === "institutes" && <CampusStatus rate={entry.resolution_rate} baseline={result.resolution_rate} />}
        <div><UnitFigures unit={entry} /><ComplexitySummary unit={entry} /></div>
      </li>)}
    </ul>}
    {result && !unit && (result.hierarchy_level === "institutes" || result.hierarchy_level === "departments")
      && result.by_employee.some((employee) => employee.completed_count > 0)
      && <Employees
        title={result.hierarchy_level === "departments" ? "Рейтинг исполнителей" : "Топ исполнителей"}
        employees={result.by_employee}
        selectedKey={selection?.employeeKey}
        onSelect={selectEmployee}
        context={context}
        departments={result.hierarchy_level === "departments"
          ? new Map(result.units.map((entry) => [entry.id, entry.name]))
          : undefined}
        top
      />}

    {unit && <div className="staff-unit-detail">
      <section className="staff-surface" aria-label="Показатели"><UnitFigures unit={unit} /><ComplexitySummary unit={unit} /></section>
      {employeesVisible && <Employees title="Сотрудники" employees={unit.employees} selectedKey={selection?.employeeKey}
        onSelect={selectEmployee} context={context} />}
      <section className="staff-surface staff-section" aria-labelledby="staff-unit-problems">
        <h2 id="staff-unit-problems">Открытые дела по темам</h2>
        {unit.problems.length ? <ul className="staff-unit-rows staff-unit-topics">
          {unit.problems.map(({ category, open_count }, index) => <li key={category}>
            <button type="button" className="staff-unit-link" aria-expanded={selectedTopic === category}
              onClick={() => onSelect({ ...selection, unitId: unit.id, category: selectedTopic === category ? undefined : category })}>
              <span id={`staff-topic-${index}`}>{category}</span><span className="staff-count">{open_count}</span><ArrowUpRight size={16} aria-hidden="true" />
            </button>
            {selectedTopic === category && <ExecutiveCases query={{ period, filter: "open", unit_id: unit.id, category }}
              label={category} labelId={`staff-topic-${index}`} api={api} revision={revision} onOpen={onOpen} />}
          </li>)}
        </ul> : <Empty>За этот период открытых дел нет.</Empty>}
        {selectedTopic && !unit.problems.some(({ category }) => category === selectedTopic)
          && <ExecutiveCases query={{ period, filter: "open", unit_id: unit.id, category: selectedTopic }}
            label={selectedTopic} api={api} revision={revision} onOpen={onOpen} />}
      </section>
      <p className="staff-unit-method">Доля решённых — среди поступивших за период. Среднее время — от поступления до закрытия. Без повторов — доля закрытых дел, для которых пока нет связанного повтора.</p>
    </div>}
  </>;
}
