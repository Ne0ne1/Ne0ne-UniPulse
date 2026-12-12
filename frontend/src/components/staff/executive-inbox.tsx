import { LockKeyhole } from "lucide-react";
import type { CaseItem } from "@/lib/staff-api";
import { CaseList, Empty } from "./ui";

export function ExecutiveInbox({ items, onOpen }: { items: CaseItem[]; onOpen: (id: number) => void }) {
  const active = items.filter(({ status }) => status !== "resolved");
  const completed = items.filter(({ status }) => status === "resolved");
  return <>
    <div className="staff-heading">
      <div>
        <p className="staff-heading-label"><LockKeyhole size={15} aria-hidden="true" />Конфиденциальная приёмная</p>
        <h1>Обращения мне</h1>
      </div>
    </div>
    <section className="staff-section staff-surface" aria-labelledby="staff-inbox-open">
      <div className="staff-section-heading"><h2 id="staff-inbox-open">Открытые обращения</h2><span className="staff-count">{active.length}</span></div>
      {active.length > 0 ? <CaseList items={active} onOpen={onOpen} extra={(item) => <p className="staff-record-context">Дело №{item.id}</p>} />
        : <Empty>Открытых личных обращений пока нет.</Empty>}
    </section>
    <section className="staff-section staff-surface" aria-labelledby="staff-inbox-completed">
      <div className="staff-section-heading"><h2 id="staff-inbox-completed">Завершённые</h2><span className="staff-count">{completed.length}</span></div>
      {completed.length > 0 ? <CaseList items={completed} onOpen={onOpen} showHistory extra={(item) => <p className="staff-record-context">Дело №{item.id}</p>} />
        : <Empty>Завершённых личных обращений пока нет.</Empty>}
    </section>
  </>;
}
