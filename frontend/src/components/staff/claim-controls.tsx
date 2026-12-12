import { useEffect, useState } from "react";
import type { CaseItem } from "@/lib/staff-api";
import { displayContext } from "./ui";

export function ClaimControls({ item, releasing, onRelease }: {
  item: CaseItem;
  releasing: boolean;
  onRelease: (id: number) => void;
}) {
  const [now, setNow] = useState(Date.now);
  const expires = item.claim_expires_at ? Date.parse(item.claim_expires_at) : NaN;
  useEffect(() => {
    if (!Number.isFinite(expires)) return;
    const timer = window.setInterval(() => {
      const current = Date.now();
      setNow(current);
      if (current >= expires) window.clearInterval(timer);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [expires]);
  const minutes = Math.ceil((expires - now) / 60000);
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  const duration = [hours > 0 && `${hours} ч`, rest > 0 && `${rest} мин`].filter(Boolean).join(" ");

  return <>
    {Number.isFinite(minutes) && <span className="staff-active-timer">
      {minutes > 0 ? `Бронь: ${duration}` : "Возвращается в очередь"}
    </span>}
    <button type="button" className="staff-text-action staff-text-action--muted" disabled={releasing || minutes <= 0}
      onClick={() => onRelease(item.id)}>{releasing ? "Освобождаем…" : "Освободить"}</button>
  </>;
}

export function ActiveClaim({ item, releasing, onOpen, onRelease }: {
  item: CaseItem;
  releasing: boolean;
  onOpen: (id: number) => void;
  onRelease: (id: number) => void;
}) {
  return <li className="staff-active-claim">
    <div>
      <strong>{item.title}</strong>
      <span className="staff-record-context">{displayContext(item.location_or_service)}</span>
    </div>
    <div className="staff-active-actions">
      <ClaimControls item={item} releasing={releasing} onRelease={onRelease} />
      <button type="button" className="staff-button staff-button--primary" onClick={() => onOpen(item.id)}>Открыть</button>
    </div>
  </li>;
}
