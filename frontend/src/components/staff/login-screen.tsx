import { ArrowRight, ChevronDown } from "lucide-react";
import { useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { staffError } from "@/lib/staff-api";
import type { LoginInput, StaffDirection, StaffOptions, StaffRole } from "@/lib/staff-api";
import { Back, Feedback, Loading } from "./ui";

function searchKey(value: string) {
  return value.trim().toLocaleLowerCase("ru").replace(/ё/g, "е");
}

export function LoginScreen({ options, optionsError, retry, onSignIn, onCancel, notice }: {
  options?: StaffOptions;
  optionsError?: string;
  retry: () => void;
  onSignIn: (input: LoginInput) => Promise<void>;
  onCancel?: () => void;
  notice?: string;
}) {
  const [role, setRole] = useState<StaffRole>("employee");
  const [department, setDepartment] = useState("");
  const [direction, setDirection] = useState<StaffDirection | "">("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const lock = useRef(false);
  const [query, setQuery] = useState("");
  const [accountOpen, setAccountOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const accounts = (options?.demo_presets ?? []).flatMap(({ is_demo, ...preset }) => {
    if (!is_demo || !preset.email) return [];
    const department = options?.departments.find(({ id }) => id === preset.department_id);
    const direction = options?.executive_roles.find(({ role }) => role === preset.role)?.directions
      .find(({ id }) => id === preset.direction);
    return [{
      preset, address: preset.email,
      scope: preset.building_scope ?? department?.name ?? direction?.name ?? "Руководство ЧГУ",
    }];
  });
  const term = searchKey(query);
  const selected = accounts.find(({ address }) => address.toLowerCase() === term);
  const choices = accounts.filter(({ preset, address, scope }) =>
    selected !== undefined || searchKey(`${preset.full_name} ${address} ${scope}`).includes(term));

  function selectAccount(address: string) {
    setQuery(address);
    setAccountOpen(false);
    setActive(-1);
  }

  function onAccountKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape" && accountOpen) {
      event.preventDefault();
      setAccountOpen(false);
      setActive(-1);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setAccountOpen(true);
      if (!choices.length) return;
      const next = event.key === "ArrowDown" ? Math.min(active + 1, choices.length - 1)
        : active < 0 ? choices.length - 1 : Math.max(active - 1, 0);
      setActive(next);
      requestAnimationFrame(() => document.getElementById(`staff-account-option-${next}`)?.scrollIntoView({ block: "nearest" }));
    } else if (event.key === "Enter" && accountOpen && choices[active]) {
      event.preventDefault();
      selectAccount(choices[active].address);
    } else if (event.key === "Enter" && accountOpen && !selected) {
      event.preventDefault();
      if (choices.length === 1) selectAccount(choices[0].address);
    }
  }

  const executive = options?.executive_roles.find((option) => option.role === role);
  const selectedDirection = direction || executive?.default_direction || undefined;

  async function enter(input: LoginInput, key: string) {
    if (lock.current) return;
    lock.current = true;
    setPending(key);
    setError("");
    try {
      await onSignIn(input);
    } catch (failure) {
      setError(staffError(failure));
    } finally {
      lock.current = false;
      setPending("");
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim() || (role === "employee" && !department)) return;
    void enter({
      full_name: name.trim(), role, email: email.trim() || undefined,
      department_id: role === "employee" ? department : undefined,
      direction: role === "vice_rector" ? selectedDirection : undefined,
    }, "form");
  }

  return (
    <div className="staff-login">
      {onCancel && <Back onClick={onCancel}>К текущему профилю</Back>}
      <section className="staff-login-card staff-surface" aria-labelledby="staff-login-title">
        <header className="staff-heading">
          <div>
            <h1 id="staff-login-title">Вход в рабочее место</h1>
            <p className="staff-heading-note">Выберите корпоративную учётную запись ЧГУ</p>
          </div>
        </header>
        <Feedback text={notice ?? ""} calm />
        <Feedback text={error} />
        {optionsError && <Feedback text={optionsError} retry={retry} />}
        {!options && !optionsError && <Loading label="Загружаем профили…" />}
        {options && <>
          <form className="staff-form" onSubmit={(event) => {
            event.preventDefault();
            if (selected) void enter(selected.preset, "account");
          }}>
            <div className="staff-account">
              <label htmlFor="staff-account-email">Корпоративная почта</label>
              <div className="staff-account-field">
                <input id="staff-account-email" role="combobox" value={query} inputMode="email" autoComplete="off"
                  placeholder="имя@chesu.ru" disabled={Boolean(pending)}
                  aria-expanded={accountOpen} aria-autocomplete="list" aria-controls={accountOpen ? "staff-account-list" : undefined}
                  aria-activedescendant={accountOpen && choices[active] ? `staff-account-option-${active}` : undefined}
                  onFocus={() => setAccountOpen(true)} onClick={() => setAccountOpen(true)}
                  onBlur={() => { setAccountOpen(false); setActive(-1); }}
                  onChange={(event) => {
                    const value = event.target.value;
                    setQuery(value);
                    setAccountOpen(!accounts.some(({ address }) => address.toLowerCase() === searchKey(value)));
                    setActive(-1);
                  }}
                  onKeyDown={onAccountKey} />
                <ChevronDown size={16} aria-hidden="true" />
              </div>
              {accountOpen && <ul id="staff-account-list" className="staff-account-list" role="listbox" aria-label="Учётные записи ЧГУ">
                {choices.map(({ preset, address, scope }, index) => <li id={`staff-account-option-${index}`} key={address}
                  role="option" aria-selected={index === active} onMouseDown={(event) => event.preventDefault()}
                  onClick={() => selectAccount(address)}>
                  <strong>{preset.full_name}</strong><span>{address}</span><small>{scope}</small>
                </li>)}
                {!choices.length && <li className="staff-account-empty" role="presentation">Профили не найдены</li>}
              </ul>}
            </div>
            <button type="submit" className="staff-button staff-button--primary staff-login-submit" disabled={!selected || Boolean(pending)}>
              {pending === "account" ? "Входим…" : "Войти"} <ArrowRight size={16} aria-hidden="true" />
            </button>
          </form>
          <p className="staff-login-note">Локальный вход по профилю</p>
        <details className="staff-own-profile">
          <summary>Войти с другим профилем <ChevronDown size={16} aria-hidden="true" /></summary>
          <form className="staff-form" onSubmit={submit}>
            <label>Имя и фамилия
              <input name="name" autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} maxLength={120} required placeholder="Например, Анна Белова" />
            </label>
            <label>Роль
              <select value={role} onChange={(event) => setRole(event.target.value as StaffRole)}>
                <option value="employee">Сотрудник подразделения</option>
                {options.executive_roles.map((option) => <option key={option.role} value={option.role}>{option.name}</option>)}
              </select>
            </label>
            {role === "employee" && <label>Подразделение
              <select value={department} onChange={(event) => setDepartment(event.target.value)} required>
                <option value="" disabled>Выберите подразделение</option>
                {options.departments.map((item) => <option key={item.id} value={item.id}>{item.id} · {item.name}</option>)}
              </select>
            </label>}
            {role === "vice_rector" && <label>Направление
              <select value={selectedDirection} onChange={(event) => setDirection(event.target.value as StaffDirection)}>
                {executive?.directions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </label>}
            {executive && <p className="staff-form-note">{executive.description}</p>}
            <label>Эл. почта <span className="staff-optional">необязательно</span>
              <input name="email" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} maxLength={254} placeholder="name@example.org" />
            </label>
            <div className="staff-actions">
              <button type="submit" className="staff-button staff-button--primary" disabled={Boolean(pending)}>
                {pending === "form" ? "Входим…" : "Войти"} <ArrowRight size={16} aria-hidden="true" />
              </button>
            </div>
          </form>
        </details>
        </>}
      </section>
    </div>
  );
}
