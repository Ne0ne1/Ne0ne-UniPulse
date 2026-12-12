import { ArrowUpRight, History, MessagesSquare } from "lucide-react";
import type { MyCasesData, StaffDepartment } from "@/lib/staff-api";
import { ActiveClaim } from "./claim-controls";
import { CaseList, Empty, Feedback, resolutionDuration, resolutionPercent, staffDate } from "./ui";
import { useClaimExpiration } from "./workspace-state";

export function MyCases({ result, departments, onOpen, onOpenRecurrence, onRelease, releasing, onExpired, conflict }: {
  result: MyCasesData;
  departments: StaffDepartment[];
  onOpen: (id: number) => void;
  onOpenRecurrence: (id: number) => void;
  onRelease: (id: number) => void;
  releasing: boolean;
  onExpired: () => void;
  conflict?: string;
}) {
  const { active, help_requests: help, completed, recurrence_notices: recurrences, personal_stats: personal } = result;
  const firstExpiry = active.flatMap(({ claim_expires_at }) => claim_expires_at ? [claim_expires_at] : []).sort()[0];
  useClaimExpiration(firstExpiry, onExpired);

  return (
    <>
      <div className="staff-heading"><div><h1>Мои дела</h1></div></div>
      <Feedback text={conflict ?? ""} calm />
      <section className="staff-section staff-surface staff-personal" aria-labelledby="staff-personal">
        <div className="staff-section-heading"><h2 id="staff-personal">Ваш результат</h2></div>
        {personal.completed_count > 0
          ? <dl className="staff-personal-figures">
            <div><dt>Решено</dt><dd>{personal.completed_count}</dd></div>
            <div><dt>Высокой сложности</dt><dd>{personal.completed_hard_count}</dd></div>
            <div><dt>Среднее время</dt><dd>{resolutionDuration(personal.average_resolution_minutes)}</dd></div>
            <div><dt>Без повторов</dt><dd>{resolutionPercent(personal.no_recurrence_rate)}</dd></div>
          </dl>
          : <p className="staff-muted">Появится после первого завершённого дела</p>}
      </section>
      <section className="staff-section staff-surface" aria-labelledby="staff-mine-active">
        <div className="staff-section-heading"><h2 id="staff-mine-active">Активные дела</h2><span className="staff-count">{active.length}</span></div>
        {active.length ? <ul>
          {active.map((item) => <ActiveClaim key={item.id} item={item} releasing={releasing} onOpen={onOpen} onRelease={onRelease} />)}
        </ul> : <Empty>У вас пока нет активных дел.</Empty>}
      </section>
      <section className="staff-section staff-surface" aria-labelledby="staff-mine-help">
        <div className="staff-section-heading"><h2 id="staff-mine-help">Запросы о помощи</h2><span className="staff-count">{help.length}</span></div>
        {help.length ? <ul className="staff-records">
          {help.map((request) => (
            <li className="staff-record" key={request.id}>
              <div className="staff-row-icon"><MessagesSquare size={19} aria-hidden="true" /></div>
              <div className="staff-record-main">
                {request.status === "open" ?
                  <button type="button" className="staff-record-title" onClick={() => onOpen(request.incident_id)}>Дело №{request.incident_id}</button>
                  : <strong>Дело №{request.incident_id}</strong>}
                <p className="staff-record-context">{request.requested_by_name} · {departments.find(({ id }) => id === request.target_department_id)?.name ?? request.target_department_id} · {staffDate(request.created_at)}</p>
                <p className="staff-history-summary">{request.note}</p>
              </div>
              <span className="staff-tag" data-tone={request.status === "closed" ? "done" : "neutral"}>{request.status === "closed" ? "Закрыт" : "Открыт"}</span>
            </li>
          ))}
        </ul> : <Empty>Запросов о помощи пока нет.</Empty>}
      </section>
      <section className="staff-section staff-surface" aria-labelledby="staff-mine-recurrences">
        <div className="staff-section-heading"><h2 id="staff-mine-recurrences">Уведомления о возможных повторах</h2><span className="staff-count">{recurrences.length}</span></div>
        {recurrences.length ? <ul className="staff-records">
          {recurrences.map((notice) => (
            <li className="staff-record" key={notice.incident_id}>
              <div className="staff-row-icon" data-tone="warm"><History size={19} aria-hidden="true" /></div>
              <div className="staff-record-main">
                <p>{notice.text}</p>
                <p className="staff-record-context">Предыдущее дело №{notice.previous_incident_id}</p>
              </div>
              <button type="button" className="staff-button staff-button--quiet" onClick={() => onOpenRecurrence(notice.incident_id)}>К новому делу <ArrowUpRight size={15} aria-hidden="true" /></button>
            </li>
          ))}
        </ul> : <Empty>Уведомлений о повторах пока нет.</Empty>}
      </section>
      <section className="staff-section staff-surface" aria-labelledby="staff-mine-history">
        <div className="staff-section-heading"><h2 id="staff-mine-history">История завершённых дел</h2><span className="staff-count">{completed.length}</span></div>
        {completed.length ? <CaseList items={completed} onOpen={onOpen} showHistory /> : <Empty>Завершённых дел пока нет.</Empty>}
      </section>
    </>
  );
}
