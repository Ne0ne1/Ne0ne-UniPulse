"use client";

import {
  Activity, ArrowRight, BookOpen, CalendarDays, Check, ClipboardCheck, Clock, FileBadge2,
  FileText, Folder, Library, List, Megaphone, MessageSquare, Search, Settings,
  Sparkles, Users, X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import "@/app/mobile-ucomplex.css";
import type { DisputedAppeal } from "@/lib/types";
import { Composer, emptyDraft, type Draft } from "./iphone/composer";
import {
  mobileApi, mobileError, type AppealIntakeResult, type IncidentMatch, type StudentIncident,
} from "./iphone/mobile-api";
import { moveTrackedAppeal, trackAppeal, updateTrackedAppeals, useTrackedAppeals, type TrackedAppeal } from "./iphone/mobile-session";
import { MyAppeals, type ClarifiedAppeal } from "./iphone/my-appeals";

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
    tone: "uc-av-blue",
    actor: "А. В. Соколов",
    action: "заполнил протокол занятия",
    detail: "по дисциплине «Компьютерные сети» (б-р Дудаева, 17, ауд. 3-21)",
    time: "11 декабря в 09:15",
  },
  {
    id: "ev-2",
    initials: "ЕМ",
    tone: "uc-av-teal",
    actor: "Е. Н. Миронова",
    action: "заполнила протокол занятия",
    detail: "по дисциплине «Математический анализ» (корпус №2, ул. А. Шерипова, 32)",
    time: "11 декабря в 08:40",
  },
  {
    id: "ev-3",
    initials: "УО",
    tone: "uc-av-plum",
    actor: "Учебный отдел ЧГУ",
    action: "обновил расписание занятий",
    detail: "для учебной группы ИВТ-201 на текущую неделю",
    time: "10 декабря в 16:20",
  },
  {
    id: "ev-4",
    initials: "ДВ",
    tone: "uc-av-slate",
    actor: "Д. Р. Валиев",
    action: "заполнил протокол рубежного контроля",
    detail: "по дисциплине «Базы данных» (б-р Дудаева, 17, ауд. 2-05)",
    time: "9 декабря в 11:45",
  },
];

const demoDisciplines = [
  { name: "Введение в специальность", control: "Зачет" },
  { name: "Иностранный язык", control: "Зачет" },
  { name: "Математический анализ", control: "Экзамен" },
  { name: "Компьютерные сети", control: "Экзамен" },
  { name: "Базы данных", control: "Экзамен" },
  { name: "История России", control: "Экзамен" },
  { name: "Экономическая теория", control: "Зачет" },
];

const demoGrades = [
  { subject: "Компьютерные сети", teacher: "А. В. Соколов", date: "11 декабря 2026 г.", mark: "5", attendance: "100%" },
  { subject: "Математический анализ", teacher: "Е. Н. Миронова", date: "9 декабря 2026 г.", mark: "4", attendance: "94%" },
  { subject: "Базы данных", teacher: "Д. Р. Валиев", date: "6 декабря 2026 г.", mark: "5", attendance: "100%" },
  { subject: "Иностранный язык", teacher: "О. К. Орлова", date: "4 декабря 2026 г.", mark: "", attendance: "100%" },
];

const railItems: Array<{ id: string; label: string; icon: typeof Megaphone; target?: PortalSection }> = [
  { id: "events", label: "События", icon: Megaphone, target: "events" },
  { id: "survey", label: "Анкетирование", icon: ClipboardCheck, target: "events" },
  { id: "disciplines", label: "Дисциплины", icon: List, target: "disciplines" },
  { id: "exams", label: "Результаты экзаменов", icon: BookOpen, target: "grades" },
  { id: "materials", label: "Материалы", icon: FileText, target: "disciplines" },
  { id: "certificates", label: "Справки", icon: FileBadge2, target: "certificates" },
  { id: "users", label: "Пользователи", icon: Users, target: "events" },
  { id: "messages", label: "Сообщения", icon: MessageSquare, target: "events" },
  { id: "library", label: "Библиотека", icon: Library, target: "disciplines" },
  { id: "docs", label: "Документы", icon: Folder, target: "certificates" },
  { id: "grades", label: "Успеваемость", icon: CalendarDays, target: "grades" },
  { id: "settings", label: "Настройки", icon: Settings, target: "events" },
];

type Props = {
  disputed: DisputedAppeal[] | undefined;
  disputedError: string;
  onRefresh: () => void;
};

type IncidentSnapshot = { id: number; revision: number; data?: StudentIncident; error?: string };

export function UComplexDemo({ disputed, disputedError, onRefresh }: Props) {
  const [section, setSection] = useState<PortalSection>("events");
  const [portalSearch, setPortalSearch] = useState("");
  const [certOrg, setCertOrg] = useState("");
  const [certPlace, setCertPlace] = useState("По месту требования");
  const [certHint, setCertHint] = useState("");

  const [assistant, setAssistant] = useState<"compose" | "match" | "activity" | null>(null);
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [match, setMatch] = useState<IncidentMatch | null>(null);
  const [listening, setListening] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const mutation = useRef(false);
  const launcher = useRef<HTMLButtonElement>(null);
  const assistantHeading = useRef<HTMLHeadingElement>(null);
  const assistantScroll = useRef<HTMLDivElement>(null);

  const items = useTrackedAppeals();
  const [selected, setSelected] = useState<number | null>(null);
  const [clarified, setClarified] = useState<ClarifiedAppeal[]>([]);
  const trackedIds = new Set(items.map((item) => item.appeal_id));
  const visibleDisputes = disputed?.filter((item) => trackedIds.has(item.appeal_id));
  const pending = visibleDisputes?.filter((item) =>
    clarified.find((entry) => entry.item.appeal_id === item.appeal_id)?.result.disputed ?? true,
  );
  const pendingCount = pending?.length ?? 0;
  const text = draft.text.trim();
  const photoUrl = draft.photo?.url;

  useEffect(() => () => {
    if (photoUrl) URL.revokeObjectURL(photoUrl);
  }, [photoUrl]);

  useEffect(() => {
    if (assistant === null) {
      launcher.current?.focus({ preventScroll: true });
      launcher.current = null;
      return;
    }
    assistantHeading.current?.focus({ preventScroll: true });
    if (assistantScroll.current) assistantScroll.current.scrollTop = 0;
  }, [assistant]);

  const studentId = assistant === "activity" ? items.find((item) => item.appeal_id === selected)?.incident_id : undefined;
  const [detailRevision, setDetailRevision] = useState(0);
  const [student, setStudent] = useState<IncidentSnapshot>();
  const currentStudent = student?.id === studentId ? student : undefined;

  useEffect(() => {
    if (studentId === undefined) return;
    const controller = new AbortController();
    mobileApi.studentIncident(studentId, controller.signal).then(
      (data) => {
        if (controller.signal.aborted) return;
        updateTrackedAppeals(data, studentId);
        setStudent({ id: studentId, revision: detailRevision, data });
      },
      (reason) => {
        if (!controller.signal.aborted) setStudent({ id: studentId, revision: detailRevision, error: mobileError(reason) });
      },
    );
    return () => controller.abort();
  }, [detailRevision, studentId]);

  async function submit(action: () => Promise<void>) {
    if (mutation.current || listening) return;
    mutation.current = true;
    setBusy(true);
    setError("");
    try {
      await action();
      onRefresh();
    } catch (reason) {
      setError(mobileError(reason));
    } finally {
      mutation.current = false;
      setBusy(false);
    }
  }

  function record(result: AppealIntakeResult, joined: boolean) {
    trackAppeal(result, joined);
    setDraft(emptyDraft);
    setMatch(null);
    setSelected(result.appeal_id);
    setDetailRevision((value) => value + 1);
    setAssistant("activity");
  }

  async function intake() {
    const result = await mobileApi.intake({
      text: text.length >= 3 ? text : ["Фото проблемы от студента", text].filter(Boolean).join(" · "),
      author_role: "student",
      is_anonymous: draft.anonymous,
      attachment_name: draft.photo?.name,
    });
    record(result, false);
  }

  function send() {
    void submit(async () => {
      if (!draft.anonymous && !draft.photo) {
        const preview = await mobileApi.preview(
          { text, author_role: "student" }, AbortSignal.timeout(2500),
        ).catch(() => undefined);
        if (preview?.matching_incident && !preview.is_safety_critical && preview.intent_type === "incident") {
          setMatch(preview.matching_incident);
          setAssistant("match");
          return;
        }
      }
      await intake();
    });
  }

  function confirmMatch(id: number) {
    void submit(async () => {
      const result = await mobileApi.join(id, "student", text);
      record(result, true);
    });
  }

  function clarify(item: DisputedAppeal, answer: string) {
    void submit(async () => {
      const result = await mobileApi.clarify(item.appeal_id, answer);
      moveTrackedAppeal(item.appeal_id, result.incidentId);
      setClarified((previous) => [{ item, answer, result }, ...previous.filter((entry) => entry.item.appeal_id !== item.appeal_id)]);
      setSelected(null);
      setDetailRevision((value) => value + 1);
    });
  }

  function selectTracked(item: TrackedAppeal) {
    if (selected === item.appeal_id) {
      setSelected(null);
      return;
    }
    setSelected(item.appeal_id);
    setDetailRevision((value) => value + 1);
  }

  function refreshActivity() {
    setError("");
    onRefresh();
    const item = items.find((entry) => entry.appeal_id === selected) ?? items[0];
    if (item) {
      setSelected(item.appeal_id);
      setDetailRevision((value) => value + 1);
    }
  }

  function showAssistant(next: "compose" | "activity", trigger?: HTMLButtonElement) {
    if (mutation.current || listening) return;
    if (trigger) launcher.current = trigger;
    if (next === "activity") refreshActivity();
    setError("");
    setAssistant(next);
  }

  function closeAssistant() {
    if (mutation.current) return;
    setError("");
    setAssistant(null);
  }

  const assistantOpen = assistant !== null;
  const filteredEvents = portalSearch.trim()
    ? demoEvents.filter((ev) => `${ev.actor} ${ev.action} ${ev.detail}`.toLowerCase().includes(portalSearch.trim().toLowerCase()))
    : demoEvents;

  const portalContent = (
    <>
      <div className="uc-topbar">
        <label className="uc-search">
          <input
            type="search"
            value={portalSearch}
            onChange={(event) => setPortalSearch(event.target.value)}
            placeholder="Поиск пользователей…"
            aria-label="Поиск в UComplex"
          />
          <Search size={17} aria-hidden="true" />
        </label>
        <div className="uc-domain-tag">
          <span>ucomplex.org · ЧГУ</span>
        </div>
      </div>

      <header className="uc-banner">
        <h1>{sectionMeta[section].title}</h1>
        <nav className="uc-subtabs" aria-label="Разделы UComplex">
          {(Object.keys(sectionMeta) as PortalSection[]).map((key) => (
            <button
              key={key}
              type="button"
              className={section === key ? "uc-subtab-active" : ""}
              aria-pressed={section === key}
              onClick={() => setSection(key)}
            >
              {sectionMeta[key].tabLabel}
            </button>
          ))}
        </nav>
      </header>

      <div className="uc-content">
        <div className="uc-student-strip">
          <span><strong>Студент ЧГУ</strong> · Группа ИВТ-201</span>
          <button
            type="button"
            className="uc-unipulse-cta"
            onClick={(event) => showAssistant("compose", event.currentTarget)}
          >
            <Activity size={15} /> Помощник UniPulse
          </button>
        </div>

        {section === "events" && (
          <div className="uc-feed" aria-label="Лента событий UComplex">
            {pendingCount > 0 && (
              <button
                type="button"
                className="uc-event-row uc-event-highlight uc-event-action"
                onClick={(event) => showAssistant("activity", event.currentTarget)}
              >
                <span className="uc-event-av uc-av-mint"><Sparkles size={18} /></span>
                <div className="uc-event-body">
                  <p>
                    <strong>UniPulse ЧГУ</strong> просит уточнить обращение{" "}
                    <strong>{pending?.[0]?.external_id}</strong> — нажмите, чтобы ответить.
                  </p>
                  <span className="uc-event-time"><Clock size={13} /> Активно сейчас</span>
                </div>
              </button>
            )}
            {filteredEvents.map((ev) => (
              <article className="uc-event-row" key={ev.id}>
                <span className={`uc-event-av ${ev.tone}`}>{ev.initials}</span>
                <div className="uc-event-body">
                  <p>{ev.actor} <strong>{ev.action}</strong> {ev.detail}</p>
                  <span className="uc-event-time"><Clock size={13} /> {ev.time}</span>
                </div>
              </article>
            ))}
            {filteredEvents.length === 0 && (
              <p className="uc-empty-note">По запросу «{portalSearch}» событий не найдено.</p>
            )}
          </div>
        )}

        {section === "disciplines" && (
          <ul className="uc-discipline-list" aria-label="Дисциплины">
            {demoDisciplines.map((item) => (
              <li className="uc-discipline-row" key={item.name}>
                <span>{item.name}</span>
                <span className="uc-control-pill">{item.control}</span>
              </li>
            ))}
          </ul>
        )}

        {section === "certificates" && (
          <div className="uc-cert-box">
            <p className="uc-cert-lead">
              Сформулируйте, пожалуйста, Ваш заказ на справку об обучении.
            </p>
            <label className="uc-cert-field">
              Название организации:
              <input value={certOrg} onChange={(e) => setCertOrg(e.target.value)} placeholder="Например, По месту требования" />
            </label>
            <label className="uc-cert-field">
              Место предоставления справки:
              <select value={certPlace} onChange={(e) => setCertPlace(e.target.value)}>
                <option>По месту требования</option>
                <option>Социальный фонд</option>
                <option>Военно-учётный стол</option>
              </select>
            </label>
            <div className="uc-cert-actions">
              <button
                type="button"
                className="uc-cyan-btn"
                onClick={() => setCertHint("Заявка на справку отправлена в деканат. Уведомление о готовности придёт на почту.")}
              >
                Отправить заказ
              </button>
              <button
                type="button"
                className="text-button"
                onClick={(event) => showAssistant("compose", event.currentTarget)}
              >
                Справка задерживается? Написать в UniPulse <ArrowRight size={14} />
              </button>
            </div>
            {certHint && <p className="uc-cert-status">{certHint}</p>}
            <p className="uc-cert-footnote">
              * Срок подготовки справки об обучении в ЧГУ — до 5 рабочих дней.
            </p>
          </div>
        )}

        {section === "grades" && (
          <ul className="uc-grade-list" aria-label="Лента успеваемости">
            {demoGrades.map((row) => (
              <li className="uc-grade-row" key={`${row.subject}-${row.date}`}>
                <div>
                  <strong>{row.subject}</strong>
                  <small>{row.teacher} · {row.date} · {row.attendance}</small>
                </div>
                <div className="uc-grade-badges">
                  {row.mark ? (
                    <span className="uc-mark-circle">{row.mark}</span>
                  ) : (
                    <span className="uc-check-mark" aria-label="Присутствовал"><Check size={16} /></span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );

  return (
    <main className="uc-desktop-page">
      <div className="uc-shell uc-desktop-shell">
        <aside className="uc-rail" aria-label="Навигация портала UComplex">
          <div className="uc-avatar" title="Студент ЧГУ · Группа ИВТ-201" aria-label="Профиль студента">С</div>
          <nav className="uc-rail-nav">
            {railItems.map(({ id, label, icon: Icon, target }) => {
              const isActive = !assistantOpen && (
                (id === "events" && section === "events") ||
                (id === "disciplines" && section === "disciplines") ||
                (id === "certificates" && section === "certificates") ||
                (id === "grades" && section === "grades")
              );
              return (
                <button
                  key={id}
                  type="button"
                  className={`uc-rail-btn ${isActive ? "uc-rail-active" : ""}`}
                  title={label}
                  aria-label={label}
                  aria-current={isActive ? "page" : undefined}
                  onClick={() => {
                    if (assistantOpen) closeAssistant();
                    if (target) setSection(target);
                  }}
                >
                  <Icon size={20} strokeWidth={1.8} />
                </button>
              );
            })}
          </nav>
          <button
            type="button"
            className={`uc-rail-agent ${assistantOpen ? "uc-rail-agent-active" : ""}`}
            title="Помощник UniPulse ЧГУ"
            aria-label="Открыть помощника UniPulse"
            aria-pressed={assistantOpen}
            onClick={(event) => {
              if (assistantOpen) closeAssistant();
              else showAssistant("compose", event.currentTarget);
            }}
          >
            <Activity size={19} strokeWidth={2.2} />
            {pendingCount > 0 && <span className="uc-rail-dot">{pendingCount}</span>}
          </button>
        </aside>

        {!assistantOpen ? (
          <section className="uc-portal" aria-label="Портал UComplex ЧГУ">
            {portalContent}
          </section>
        ) : (
          <section className="uc-portal uc-unipulse-page" aria-labelledby="uc-assistant-title">
            <div className="uc-topbar">
              <div className="uc-unipulse-bar-left">
                <span className="uc-agent-icon" aria-hidden="true"><Activity size={18} /></span>
                <strong id="uc-assistant-title" ref={assistantHeading} tabIndex={-1}>UniPulse ЧГУ</strong>
              </div>
              <button type="button" className="uc-unipulse-close-btn" disabled={busy} onClick={closeAssistant}>
                <X size={16} aria-hidden="true" /> Вернуться в UComplex
              </button>
            </div>

            <header className="uc-banner uc-banner-unipulse">
              <h1>Помощник UniPulse</h1>
              <nav className="uc-subtabs" aria-label="Разделы UniPulse">
                <button
                  type="button"
                  className={assistant !== "activity" ? "uc-subtab-active" : ""}
                  aria-pressed={assistant !== "activity"}
                  disabled={busy || listening}
                  onClick={() => showAssistant("compose")}
                >
                  Отправить заявку
                </button>
                <button
                  type="button"
                  className={assistant === "activity" ? "uc-subtab-active" : ""}
                  aria-pressed={assistant === "activity"}
                  disabled={busy || listening}
                  onClick={() => showAssistant("activity")}
                >
                  Отправленные заявки{pendingCount > 0 ? ` (${pendingCount})` : items.length > 0 ? ` (${items.length})` : ""}
                </button>
              </nav>
            </header>

            <div className="uc-unipulse-body" ref={assistantScroll}>
              <div className="uc-unipulse-inner">
                {assistant === "compose" && (
                  <Composer
                    draft={draft}
                    error={error}
                    busy={busy}
                    listening={listening}
                    onDraft={(patch) => setDraft((previous) => ({ ...previous, ...patch }))}
                    onVoice={setListening}
                    onIntake={send}
                  />
                )}
                {assistant === "match" && match && (
                  <section className="um-page" aria-label="Подтверждение совпадения">
                    <h3>Уже есть открытое обращение</h3>
                    <p>{match.title}</p>
                    {error && <p className="um-error" role="alert">{error}</p>}
                    <div className="um-card-actions">
                      <button type="button" className="button primary" disabled={busy}
                        onClick={() => confirmMatch(match.id)}>Подтвердить (+1)</button>
                      <button type="button" className="button" disabled={busy}
                        onClick={() => void submit(intake)}>Отправить отдельно</button>
                    </div>
                  </section>
                )}
                {assistant === "activity" && (
                  <MyAppeals
                    items={items}
                    disputed={visibleDisputes}
                    clarified={clarified}
                    error={error || disputedError}
                    busy={busy}
                    selected={selected}
                    detail={currentStudent?.data}
                    statusLoading={studentId !== undefined && currentStudent?.revision !== detailRevision}
                    statusError={currentStudent?.error ?? ""}
                    onRefresh={refreshActivity}
                    onSelect={selectTracked}
                    onClarify={clarify}
                    onCompose={() => showAssistant("compose")}
                  />
                )}
              </div>
            </div>
          </section>
        )}
      </div>
    </main>
  );
}
