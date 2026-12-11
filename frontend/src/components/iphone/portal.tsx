import { Activity, ArrowRight, Check, ChevronDown, Clock, Search, Sparkles } from "lucide-react";
import { useState } from "react";
import type { DisputedAppeal } from "@/lib/types";
import { RolePicker } from "./phone-shell";
import type { AuthorRole } from "./mobile-api";

type PortalSection = "events" | "disciplines" | "certificates" | "grades";

const sectionMeta: Record<PortalSection, { title: string; tabLabel: string }> = {
  events: { title: "События", tabLabel: "События" },
  disciplines: { title: "Дисциплины", tabLabel: "Дисциплины" },
  certificates: { title: "Справки", tabLabel: "Справки" },
  grades: { title: "Успеваемость", tabLabel: "Успеваемость" },
};

const demoEvents = [
  {
    id: "ev-1",
    initials: "АС",
    tone: "blue",
    actor: "Преподаватель А. В. Соколов",
    action: "заполнил протокол занятия",
    detail: "по дисциплине «Компьютерные сети» (б-р Дудаева, 17, ауд. 3-21)",
    time: "11 декабря в 09:15",
  },
  {
    id: "ev-2",
    initials: "ЕМ",
    tone: "teal",
    actor: "Преподаватель Е. Н. Миронова",
    action: "заполнила протокол занятия",
    detail: "по дисциплине «Математический анализ» (корпус №2, ул. А. Шерипова, 32, ауд. 210)",
    time: "11 декабря в 08:40",
  },
  {
    id: "ev-3",
    initials: "УО",
    tone: "plum",
    actor: "Учебно-методическое управление",
    action: "обновило расписание занятий",
    detail: "для учебной группы ИВТ-201 на текущую неделю",
    time: "10 декабря в 16:20",
  },
  {
    id: "ev-4",
    initials: "ДВ",
    tone: "slate",
    actor: "Преподаватель Д. Р. Валиев",
    action: "заполнил протокол рубежного контроля",
    detail: "по дисциплине «Базы данных» (б-р Дудаева, 17, ауд. 2-05)",
    time: "9 декабря в 11:45",
  },
  {
    id: "ev-5",
    initials: "БЧ",
    tone: "teal",
    actor: "Библиотека ЧГУ (ул. А. Шерипова, 32)",
    action: "обновила инструкции удалённого доступа",
    detail: "к электронной библиотечной системе ЭБС «Лань» через личный кабинет",
    time: "8 декабря в 14:10",
  },
] as const;

const demoDisciplines = [
  { name: "Компьютерные сети", place: "б-р Дудаева, 17 · ауд. 3-21", control: "Экзамен" },
  { name: "Прикладная информатика", place: "ул. А. Шерипова, 32 · ауд. 305", control: "Экзамен" },
  { name: "Математический анализ", place: "корпус №2, Шерипова, 32 · ауд. 210", control: "Экзамен" },
  { name: "Базы данных", place: "б-р Дудаева, 17 · ауд. 2-05", control: "Экзамен" },
  { name: "Иностранный язык", place: "корпус №1, Шерипова, 32 · ауд. 104", control: "Зачет" },
  { name: "История России", place: "б-р Дудаева, 17 · ауд. 3-42", control: "Экзамен" },
  { name: "Введение в специальность", place: "б-р Дудаева, 17 · ауд. 2-17", control: "Зачет" },
] as const;

const demoGrades = [
  { subject: "Компьютерные сети", teacher: "А. В. Соколов", date: "11 декабря 2026 г.", mark: "5", attendance: "100%" },
  { subject: "Математический анализ", teacher: "Е. Н. Миронова", date: "9 декабря 2026 г.", mark: "4", attendance: "94%" },
  { subject: "Базы данных", teacher: "Д. Р. Валиев", date: "6 декабря 2026 г.", mark: "5", attendance: "100%" },
  { subject: "Иностранный язык", teacher: "О. К. Орлова", date: "4 декабря 2026 г.", mark: "", attendance: "100%" },
  { subject: "Прикладная информатика", teacher: "А. В. Соколов", date: "2 декабря 2026 г.", mark: "5", attendance: "96%" },
] as const;

const roleNames: Record<AuthorRole, string> = {
  student: "Демо-студент · ИВТ-201",
  teacher: "Преподаватель · Кафедра ИТ",
  staff: "Сотрудник · Деканат",
};

export function Portal({
  role,
  onRole,
  disabled,
  pendingDispute,
  onOpenDispute,
  onCompose,
  onPulse,
  onFaqCert,
  onDelay,
}: {
  role: AuthorRole;
  onRole: (role: AuthorRole) => void;
  disabled: boolean;
  pendingDispute?: DisputedAppeal;
  onOpenDispute: () => void;
  onCompose: () => void;
  onPulse: () => void;
  onFaqCert: () => void;
  onDelay: () => void;
}) {
  const [section, setSection] = useState<PortalSection>("events");
  const [search, setSearch] = useState("");
  const [certOrg, setCertOrg] = useState("");
  const [certPlace, setCertPlace] = useState("По месту требования");
  const [certHint, setCertHint] = useState("");

  const query = search.trim().toLowerCase();
  const filteredEvents = query
    ? demoEvents.filter((ev) => `${ev.actor} ${ev.action} ${ev.detail}`.toLowerCase().includes(query))
    : demoEvents;

  return (
    <div className="um-uc-root">
      <header className="um-uc-banner">
        <div className="um-uc-domain">
          <a href="https://ucomplex.org/" target="_blank" rel="noreferrer" aria-label="Открыть официальный UComplex">
            ucomplex.org · ЧГУ <ArrowRight size={13} aria-hidden="true" />
          </a>
          <span className="um-uc-demo-tag">Демо</span>
        </div>
        <h1>{sectionMeta[section].title}</h1>
        <nav className="um-uc-subtabs" aria-label="Разделы UComplex">
          {(Object.keys(sectionMeta) as PortalSection[]).map((key) => (
            <button
              key={key}
              type="button"
              className={section === key ? "um-uc-subtab-active" : ""}
              aria-pressed={section === key}
              onClick={() => setSection(key)}
            >
              {sectionMeta[key].tabLabel}
            </button>
          ))}
        </nav>
      </header>

      <div className="um-uc-strip">
        <span><strong>{roleNames[role]}</strong></span>
        <button type="button" className="um-uc-strip-link" onClick={onPulse} disabled={disabled}>
          <Activity size={12} /> Пульс кампуса
        </button>
      </div>
      <div className="um-uc-topbar">
        {section === "events" && <label className="um-uc-search">
          <Search size={15} aria-hidden="true" />
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Поиск по событиям"
            aria-label="Поиск по событиям UComplex"
          />
        </label>}
        <RolePicker role={role} onRole={onRole} disabled={disabled} />
      </div>

      <div className="um-uc-content">
        {section === "events" && (
          <div className="um-uc-feed" aria-label="Лента событий UComplex">
            {pendingDispute && (
              <button
                type="button"
                className="um-uc-event-row um-uc-event-dispute"
                onClick={onOpenDispute}
                disabled={disabled}
              >
                <span className="um-uc-av um-uc-av-amber" aria-hidden="true"><Sparkles size={17} /></span>
                <span className="um-uc-event-body">
                  <span className="um-uc-event-text">
                    <strong>Требуется уточнение</strong> по обращению {pendingDispute.external_id}
                  </span>
                  <span className="um-uc-event-time">Ответить в чате <ArrowRight size={13} aria-hidden="true" /></span>
                </span>
              </button>
            )}

            <button
              type="button"
              className="um-uc-event-row um-uc-event-unipulse"
              onClick={onCompose}
              disabled={disabled}
            >
              <span className="um-uc-av um-uc-av-mint" aria-hidden="true"><Activity size={17} /></span>
              <span className="um-uc-event-body">
                <span className="um-uc-event-text">
                  <strong>Помощник UniPulse ЧГУ</strong>
                </span>
                <span className="um-uc-event-time">Сообщить о проблеме <ArrowRight size={13} aria-hidden="true" /></span>
              </span>
            </button>

            {filteredEvents.map((ev) => (
              <article className="um-uc-event-row" key={ev.id}>
                <span className={`um-uc-av um-uc-av-${ev.tone}`} aria-hidden="true">{ev.initials}</span>
                <div className="um-uc-event-body">
                  <p className="um-uc-event-text">
                    {ev.actor} <strong>{ev.action}</strong> {ev.detail}
                  </p>
                  <span className="um-uc-event-time"><Clock size={12} /> {ev.time}</span>
                </div>
              </article>
            ))}

            {filteredEvents.length === 0 && (
              <p className="um-uc-empty">По запросу «{search}» событий не найдено.</p>
            )}
          </div>
        )}

        {section === "disciplines" && (
          <ul className="um-uc-list" aria-label="Дисциплины UComplex">
            {demoDisciplines.map((item) => (
              <li className="um-uc-discipline-row" key={item.name}>
                <div>
                  <strong>{item.name}</strong>
                  <small>{item.place}</small>
                </div>
                <span className="um-uc-control-pill">{item.control}</span>
              </li>
            ))}
          </ul>
        )}

        {section === "certificates" && (
          <form className="um-uc-cert-box" onSubmit={(event) => {
            event.preventDefault();
            if (!disabled) setCertHint(`Заявка на справку («${certOrg.trim() || certPlace}») зарегистрирована в демо-режиме.`);
          }}>
            <p className="um-uc-cert-lead">
              Заказать справку об обучении
            </p>
            <label className="um-uc-cert-field">
              <span>Название организации:</span>
              <input
                value={certOrg}
                disabled={disabled}
                onChange={(event) => setCertOrg(event.target.value)}
                placeholder="Например, По месту требования"
              />
            </label>
            <label className="um-uc-cert-field">
              <span>Место предоставления справки:</span>
              <span className="um-select-wrap">
                <select value={certPlace} disabled={disabled} onChange={(event) => setCertPlace(event.target.value)}>
                  <option>По месту требования</option>
                  <option>Социальный фонд РФ</option>
                  <option>Военно-учётный стол ЧГУ</option>
                </select>
                <ChevronDown size={16} aria-hidden="true" />
              </span>
            </label>
            <div className="um-uc-cert-actions">
              <button
                type="submit"
                className="um-uc-cyan-btn"
                disabled={disabled}
              >
                Отправить заказ
              </button>
              <button type="button" className="um-uc-text-link" onClick={onFaqCert} disabled={disabled}>
                Правила и сроки (БЗ ЧГУ) <ArrowRight size={13} />
              </button>
            </div>
            {certHint && <p className="um-uc-cert-status" role="status">{certHint}</p>}
            <p className="um-uc-cert-footnote">
              * Регламентный срок подготовки справки об обучении в ЧГУ — <strong>до 5 рабочих дней</strong> (Отдел студенческих кадров, D04).
            </p>
            <button type="button" className="um-uc-delay-btn" onClick={onDelay} disabled={disabled}>
              Прошло больше 5 рабочих дней? Сообщить о задержке в UniPulse <ArrowRight size={14} />
            </button>
          </form>
        )}

        {section === "grades" && (
          <ul className="um-uc-list" aria-label="Лента успеваемости UComplex">
            {demoGrades.map((row) => (
              <li className="um-uc-grade-row" key={`${row.subject}-${row.date}`}>
                <div>
                  <strong>{row.subject}</strong>
                  <small>{row.teacher} · {row.date} · посещаемость {row.attendance}</small>
                </div>
                {row.mark ? (
                  <span className="um-uc-mark-circle" aria-label={`Оценка ${row.mark}`}>{row.mark}</span>
                ) : (
                  <span className="um-uc-check-mark" aria-label="Присутствовал"><Check size={16} /></span>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
