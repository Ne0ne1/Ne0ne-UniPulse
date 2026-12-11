import { Activity, BatteryFull, Bell, ChevronDown, House, Plus, Signal, Wifi } from "lucide-react";
import type { ReactNode } from "react";
import type { AuthorRole } from "./mobile-api";

export type MobileTab = "portal" | "pulse" | "compose" | "activity";

const tabs = [
  { id: "portal", label: "UComplex", icon: House },
  { id: "pulse", label: "Пульс", icon: Activity },
  { id: "compose", label: "Сообщить", icon: Plus },
  { id: "activity", label: "Мои заявки", icon: Bell },
] as const;

export function PhoneShell({ tab, onTab, busy, pending, children }: {
  tab: MobileTab;
  onTab: (tab: MobileTab) => void;
  busy: boolean;
  pending: number;
  children: ReactNode;
}) {
  return (
    <div className="um-device" role="region" aria-label="Портал в iPhone 17 Pro">
      <i className="um-physical um-action" /><i className="um-physical um-volume-up" />
      <i className="um-physical um-volume-down" /><i className="um-physical um-power" />
      <div className="um-screen" data-tab={tab}>
        <div className="um-statusbar" aria-hidden="true">
          <span>09:41</span>
          <div className="um-island" data-active={busy}><i /><i /><i /></div>
          <span className="um-system-icons"><Signal size={15} strokeWidth={2.8} /><Wifi size={15} strokeWidth={2.8} /><BatteryFull size={21} /></span>
        </div>
        <div className="um-scroll" key={tab}>{children}</div>
        <div className="um-dock">
          <nav aria-label="Навигация UComplex">
            {tabs.map(({ id, label, icon: Icon }) => (
              <button key={id} type="button" aria-current={tab === id ? "page" : undefined} onClick={() => onTab(id)}>
                <span className="um-tab-icon">
                  <Icon size={21} strokeWidth={id === "compose" ? 2.7 : 2} />
                  {id === "activity" && pending > 0 && <span className="um-tab-badge" aria-label={`Активных уточнений: ${pending}`}>{pending}</span>}
                </span>
                {label}
              </button>
            ))}
          </nav>
          <div className="um-home" aria-hidden="true" />
        </div>
      </div>
    </div>
  );
}

export function RolePicker({ role, onRole, disabled }: {
  role: AuthorRole;
  onRole: (role: AuthorRole) => void;
  disabled: boolean;
}) {
  return (
    <label className="um-role">
      <select aria-label="Роль заявителя" value={role} disabled={disabled} onChange={(event) => onRole(event.target.value as AuthorRole)}>
        <option value="student">Студент</option>
        <option value="teacher">Преподаватель</option>
        <option value="staff">Сотрудник</option>
      </select>
      <ChevronDown size={12} aria-hidden="true" />
    </label>
  );
}
