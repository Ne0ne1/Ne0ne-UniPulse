"use client";

import {
  Activity, ArrowRight, BookOpen, CalendarDays, Camera, Check, CheckCircle2, CircleHelp,
  ClipboardCheck, Clock, FileBadge2, FileText, Folder, Library, List, Megaphone,
  MessageSquare, Mic, Monitor, Search, Send, Settings, ShieldAlert, Smartphone, Sparkles, Users, X,
} from "lucide-react";
import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import { api, errorMessage } from "@/lib/api";
import { dateLabel, priorityLabels, sourceLabels } from "@/lib/labels";
import type { AppealIntakeResult, ClarificationResponse, DisputedAppeal, IncidentDetail, RagSource } from "@/lib/types";
import { ClarificationForm } from "./clarification-form";

type SpeechInput = {
  lang: string;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  abort: () => void;
};

type SpeechWindow = Window & {
  SpeechRecognition?: new () => SpeechInput;
  webkitSpeechRecognition?: new () => SpeechInput;
};

type PortalSection = "events" | "disciplines" | "certificates" | "grades";
type DeviceView = "phone" | "desktop";
type MobilePane = "portal" | "agent";

const demoTranscript = "В главном корпусе в аудитории 305 не открывается UComplex. Остальные сайты работают.";
const demoPhoto = { name: "ucomplex-error.png", url: "/ucomplex-error.png" };
const scenarios = ["Как получить справку об обучении?", "Запах гари из розетки в ауд. 108"];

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
    actor: "Преподаватель (демо) А. В. Соколов",
    action: "заполнил протокол занятия",
    detail: "по дисциплине «Прикладная информатика» (Главный корпус)",
    time: "10 декабря в 09:15",
  },
  {
    id: "ev-2",
    initials: "ЕМ",
    tone: "uc-av-teal",
    actor: "Преподаватель (демо) Е. Н. Миронова",
    action: "заполнила протокол занятия",
    detail: "по дисциплине «Математический анализ»",
    time: "10 декабря в 08:40",
  },
  {
    id: "ev-3",
    initials: "УО",
    tone: "uc-av-plum",
    actor: "Учебный отдел (демо)",
    action: "обновил расписание занятий",
    detail: "для учебной группы ИВТ-201 на текущую неделю",
    time: "9 декабря в 16:20",
  },
  {
    id: "ev-4",
    initials: "ДВ",
    tone: "uc-av-slate",
    actor: "Преподаватель (демо) Д. Р. Валиев",
    action: "заполнил протокол рубежного контроля",
    detail: "по дисциплине «Базы данных»",
    time: "8 декабря в 11:45",
  },
];

const demoDisciplines = [
  { name: "Введение в специальность", control: "Зачет" },
  { name: "Иностранный язык", control: "Зачет" },
  { name: "Математический анализ", control: "Экзамен" },
  { name: "Прикладная информатика", control: "Экзамен" },
  { name: "Базы данных", control: "Экзамен" },
  { name: "История России", control: "Экзамен" },
  { name: "Экономическая теория", control: "Зачет" },
];

const demoGrades = [
  { subject: "Прикладная информатика", teacher: "Преподаватель (демо) А. В. Соколов", date: "10 декабря 2026 г.", mark: "5", attendance: "100%" },
  { subject: "Математический анализ", teacher: "Преподаватель (демо) Е. Н. Миронова", date: "8 декабря 2026 г.", mark: "4", attendance: "94%" },
  { subject: "Базы данных", teacher: "Преподаватель (демо) Д. Р. Валиев", date: "5 декабря 2026 г.", mark: "5", attendance: "100%" },
  { subject: "Иностранный язык", teacher: "Преподаватель (демо) О. К. Орлова", date: "3 декабря 2026 г.", mark: "", attendance: "100%" },
];

const railItems: Array<{ id: string; label: string; icon: typeof Megaphone; target?: PortalSection }> = [
  { id: "events", label: "События", icon: Megaphone, target: "events" },
  { id: "survey", label: "Анкетирование (демо)", icon: ClipboardCheck, target: "events" },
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
  selfServed: number;
  onSelfServed: () => void;
  onBusyChange: (busy: boolean) => void;
  onRefresh: () => void;
  onOpenIncident: (id: number, detail?: IncidentDetail) => void;
};

export function UComplexDemo({
  disputed, disputedError, selfServed, onSelfServed, onBusyChange, onRefresh, onOpenIncident,
}: Props) {
  const [device, setDevice] = useState<DeviceView>("phone");
  const [mobilePane, setMobilePane] = useState<MobilePane>("portal");
  const [section, setSection] = useState<PortalSection>("events");
  const [portalSearch, setPortalSearch] = useState("");
  const [certOrg, setCertOrg] = useState("");
  const [certPlace, setCertPlace] = useState("По месту требования (демо)");
  const [certHint, setCertHint] = useState("");

  const [text, setText] = useState("");
  const [anonymous, setAnonymous] = useState(false);
  const [photo, setPhoto] = useState<{ name: string; url: string } | null>(null);
  const photoUrl = useRef<string | null>(null);
  const [photoError, setPhotoError] = useState("");
  const [voice, setVoice] = useState<"idle" | "listening" | "unavailable">("idle");
  const recognition = useRef<SpeechInput | null>(null);
  const [suggestions, setSuggestions] = useState<{ query: string; items: RagSource[]; error?: string }>();
  const [clarified, setClarified] = useState<{ externalId: string; result: ClarificationResponse }>();
  const [intake, setIntake] = useState<AppealIntakeResult>();
  const [busy, setBusy] = useState<"clarify" | "intake" | "">("");
  const [clarificationError, setClarificationError] = useState("");
  const [intakeError, setIntakeError] = useState("");
  const mutation = useRef(false);
  const widgetInputRef = useRef<HTMLTextAreaElement | null>(null);
  const query = text.trim();
  const canSend = (query.length >= 3 || Boolean(photo)) && voice !== "listening";
  const currentSuggestions = suggestions?.query === query ? suggestions : undefined;
  const pendingCount = disputed?.length ?? 0;

  useEffect(() => {
    if (query.length < 3) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(() => {
      void api.suggest(query, signal).then(
        (items) => {
          if (!signal.aborted) setSuggestions({ query, items });
        },
        (error: unknown) => {
          if (!signal.aborted) setSuggestions({ query, items: [], error: errorMessage(error) });
        },
      );
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  useEffect(() => () => {
    const active = recognition.current;
    recognition.current = null;
    active?.abort();
    if (photoUrl.current) URL.revokeObjectURL(photoUrl.current);
  }, []);

  function changePhoto(next: typeof photo, objectUrl: string | null = null) {
    if (photoUrl.current) URL.revokeObjectURL(photoUrl.current);
    photoUrl.current = objectUrl;
    setPhoto(next);
    setPhotoError("");
  }

  function pickPhoto(file: File) {
    if (!file.type.startsWith("image/")) {
      setPhotoError("Выберите файл изображения.");
      return;
    }
    const url = URL.createObjectURL(file);
    changePhoto({ name: file.name, url }, url);
  }

  function stopVoice() {
    const active = recognition.current;
    if (!active) return;
    recognition.current = null;
    active.abort();
    setVoice("idle");
  }

  function startVoice() {
    const browser = window as SpeechWindow;
    const Recognition = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
    if (!Recognition) {
      setVoice("unavailable");
      return;
    }
    try {
      const session = new Recognition();
      recognition.current = session;
      session.lang = "ru-RU";
      session.onresult = (event) => {
        if (recognition.current !== session) return;
        const transcript = event.results[0]?.[0]?.transcript.trim();
        if (transcript) setText((value) => [value.trim(), transcript].filter(Boolean).join(" "));
      };
      session.onerror = () => {
        if (recognition.current !== session) return;
        recognition.current = null;
        setVoice("unavailable");
      };
      session.onend = () => {
        if (recognition.current !== session) return;
        recognition.current = null;
        setVoice("idle");
      };
      session.start();
      setVoice("listening");
    } catch {
      recognition.current = null;
      setVoice("unavailable");
    }
  }

  function clearForm() {
    stopVoice();
    setText("");
    setAnonymous(false);
    setSuggestions(undefined);
    changePhoto(null);
  }

  async function submit(kind: "clarify" | "intake", run: () => Promise<void>) {
    if (mutation.current) return false;
    mutation.current = true;
    setBusy(kind);
    onBusyChange(true);
    const setError = kind === "clarify" ? setClarificationError : setIntakeError;
    setError("");
    try {
      await run();
      onRefresh();
      return true;
    } catch (error) {
      setError(errorMessage(error));
      return false;
    } finally {
      mutation.current = false;
      setBusy("");
      onBusyChange(false);
    }
  }

  function clarify(item: DisputedAppeal, answer: string) {
    return submit("clarify", async () => {
      const result = await api.clarify(item.appeal_id, { clarification_text: answer, source: "ucomplex_widget" });
      setClarified({ externalId: item.external_id, result });
    });
  }

  function sendAppeal() {
    if (!canSend) {
      setIntakeError("Напишите пару слов, продиктуйте голосом или приложите фото.");
      return;
    }
    const payloadText = query.length >= 3 ? query : `Фото проблемы от студента (${photo?.name ?? "вложение"})`;
    setIntake(undefined);
    void submit("intake", async () => {
      const result = await api.intake({
        text: payloadText,
        is_anonymous: anonymous,
        source: "ucomplex_widget",
        attachment_name: photo?.name,
      });
      setIntake(result);
      clearForm();
    });
  }

  function openAgentWith(promptText?: string) {
    setMobilePane("agent");
    if (promptText) {
      stopVoice();
      setText(promptText);
    }
    window.setTimeout(() => widgetInputRef.current?.focus(), 60);
  }

  const clarifiedIncident = clarified && (clarified.result.created_incident ?? clarified.result.updated_incident);
  const filteredEvents = portalSearch.trim()
    ? demoEvents.filter((ev) => `${ev.actor} ${ev.action} ${ev.detail}`.toLowerCase().includes(portalSearch.trim().toLowerCase()))
    : demoEvents;

  const agentContent = (
    <div className="uc-agent-body">
      <section id="pending-clarifications" className="uc-agent-card" aria-labelledby="pending-title">
        <h2 id="pending-title"><CircleHelp size={18} /> Уточнения по обращениям</h2>
        {disputedError && <p className="form-error" role="alert">{disputedError}</p>}
        {!disputed && !disputedError && <p className="muted" role="status">Загружаем уточнения…</p>}
        {disputed?.length === 0 && !disputedError && <p className="muted">Активных уточнений нет.</p>}
        {disputed?.map((item) => (
          <article className="disputed-box portal-dispute" key={item.appeal_id}>
            <h3>UniPulse просит уточнить ваше обращение {item.external_id}</h3>
            <time dateTime={item.timestamp}>{dateLabel(item.timestamp)}</time>
            <p>{item.text}</p>
            <strong>{item.clarification_question ?? item.disputed_reason ?? "Что ещё важно знать об этой проблеме?"}</strong>
            <ClarificationForm label="Ваш ответ" busy={Boolean(busy)} onSubmit={(answer) => clarify(item, answer)} />
          </article>
        ))}
        {clarificationError && <p className="form-error" role="alert">{clarificationError}</p>}
        {clarified && clarifiedIncident && (
          <div className="widget-success">
            <h3><CheckCircle2 size={18} /> {clarified.result.created_incident ? "Обращение выделено в отдельную проблему" : "Связь обновлена"}</h3>
            <p role="status">{clarified.externalId} · {clarified.result.explanation}</p>
            <button type="button" className="button primary" disabled={Boolean(busy)}
              onClick={() => onOpenIncident(clarifiedIncident.id, clarifiedIncident)}>
              Показать обновлённый граф у сотрудника <ArrowRight size={16} />
            </button>
          </div>
        )}
      </section>

      <section id="appeal-widget" className="uc-agent-card" aria-labelledby="widget-title">
        <h2 id="widget-title"><Send size={17} /> Сообщить о проблеме</h2>
        <p className="uc-agent-hint">Просто опишите ситуацию своими словами — голос, фото и анонимность необязательны. ИИ сам определит место и службу.</p>
        <form className="widget-form" onSubmit={(event) => { event.preventDefault(); sendAppeal(); }}>
          <fieldset disabled={Boolean(busy)}>
            <label className="widget-label">
              Текст обращения
              <textarea
                ref={widgetInputRef}
                className="widget-field"
                rows={3}
                value={text}
                placeholder="Опишите проблему или вопрос своими словами…"
                onChange={(event) => setText(event.target.value)}
              />
            </label>
            <div className="widget-controls" aria-label="Быстрые примеры">
              {scenarios.map((scenario) => (
                <button className="filter-chip" type="button" key={scenario} onClick={() => openAgentWith(scenario)}>{scenario}</button>
              ))}
            </div>

            {currentSuggestions?.error && <p className="form-error" role="status">{currentSuggestions.error}</p>}
            {!!currentSuggestions?.items.length && (
              <section className="widget-rag" aria-labelledby="kb-title">
                <h3 id="kb-title"><BookOpen size={18} /> База знаний ЧГУ — возможно, ответ уже есть</h3>
                <ul className="source-list">
                  {currentSuggestions.items.map((source) => (
                    <li key={source.doc_id}>
                      <span className="badge neutral">{sourceLabels[source.source_type]}</span>
                      <h4>{source.title}</h4>
                      <p>{source.snippet}</p>
                    </li>
                  ))}
                </ul>
                <button type="button" className="button" onClick={() => {
                  clearForm();
                  setIntake(undefined);
                  setIntakeError("");
                  onSelfServed();
                }}>Помогло, обращение не нужно</button>
              </section>
            )}

            <div className="uc-optional-bar">
              <span className="uc-optional-label">Дополнительно (необязательно):</span>
              <div className="widget-controls">
                {voice !== "unavailable" && (
                  <button type="button" className="button" onClick={voice === "listening" ? stopVoice : startVoice}>
                    <Mic size={15} /> {voice === "listening" ? "Стоп" : "Голос"}
                  </button>
                )}
                <button type="button" className="button" onClick={() => openAgentWith(demoTranscript)}>
                  {voice === "unavailable" ? "Демо-голос" : "Демо-диктовка"}
                </button>
                <label className="button widget-file">
                  <Camera size={15} /> Фото
                  <input type="file" accept="image/*" onChange={(event) => {
                    const file = event.target.files?.[0];
                    if (file) pickPhoto(file);
                    event.target.value = "";
                  }} />
                </label>
                <button type="button" className="button" onClick={() => changePhoto(demoPhoto)}>Демо-фото</button>
              </div>
            </div>

            {photoError && <p className="form-error" role="alert">{photoError}</p>}
            {photo && (
              <figure className="photo-preview">
                <Image src={photo.url} alt="Предпросмотр вложения" width={112} height={72} unoptimized />
                <figcaption>{photo.name}</figcaption>
                <button type="button" className="icon-button" aria-label="Удалить фото" onClick={() => changePhoto(null)}><X size={15} /></button>
              </figure>
            )}

            <div className="uc-submit-row">
              <label className="widget-checkbox">
                <input type="checkbox" checked={anonymous} onChange={(event) => setAnonymous(event.target.checked)} />
                Отправить анонимно
              </label>
              <button type="submit" className="button primary" disabled={!canSend}>
                <Send size={15} /> {busy === "intake" ? "Отправляем…" : "Отправить обращение"}
              </button>
            </div>
          </fieldset>
        </form>
        {intakeError && <p className="form-error" role="alert">{intakeError}</p>}
        {intake && (
          <div className={`widget-success ${intake.is_safety_critical ? "widget-critical" : ""}`}>
            <h3 role="status">{intake.is_safety_critical ? <ShieldAlert size={18} /> : <CheckCircle2 size={18} />}
              Обращение {intake.external_id} принято
            </h3>
            <p>{intake.category} · {priorityLabels[intake.priority]}</p>
            <button type="button" className="button primary" disabled={Boolean(busy)}
              onClick={() => onOpenIncident(intake.incident_id)}>
              Открыть в очереди сотрудника <ArrowRight size={16} />
            </button>
          </div>
        )}
      </section>
    </div>
  );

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
          <span>ucomplex.org</span>
          <span className="uc-demo-pill">ДЕМО</span>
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
          <span><strong>Демо-студент</strong> · ИВТ-201</span>
          <span className="uc-synth-note">Синтетические данные (ДЕМО)</span>
        </div>

        {section === "events" && (
          <div className="uc-feed" aria-label="Лента событий UComplex (демо)">
            {pendingCount > 0 && (
              <button
                type="button"
                className="uc-event-row uc-event-highlight uc-event-action"
                onClick={() => openAgentWith()}
              >
                <span className="uc-event-av uc-av-mint"><Sparkles size={18} /></span>
                <div className="uc-event-body">
                  <p>
                    <strong>Агент UniPulse ЧГУ</strong> просит уточнить обращение{" "}
                    <strong>{disputed?.[0]?.external_id}</strong> — нажмите, чтобы ответить.
                  </p>
                  <span className="uc-event-time"><Clock size={13} /> Активно сейчас · ДЕМО</span>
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
              <p className="uc-empty-note">По запросу «{portalSearch}» демо-событий не найдено.</p>
            )}
          </div>
        )}

        {section === "disciplines" && (
          <ul className="uc-discipline-list" aria-label="Дисциплины (демо)">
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
              Сформулируйте, пожалуйста, Ваш заказ на справку (демо-форма портала UComplex).
            </p>
            <label className="uc-cert-field">
              Название организации:
              <input value={certOrg} onChange={(e) => setCertOrg(e.target.value)} placeholder="Например, По месту требования" />
            </label>
            <label className="uc-cert-field">
              Место предоставления справки:
              <select value={certPlace} onChange={(e) => setCertPlace(e.target.value)}>
                <option>По месту требования (демо)</option>
                <option>Социальный фонд (демо)</option>
                <option>Военно-учётный стол (демо)</option>
              </select>
            </label>
            <div className="uc-cert-actions">
              <button
                type="button"
                className="uc-cyan-btn"
                onClick={() => setCertHint("Демо-заявка на справку оформлена (тестовый режим).")}
              >
                Отправить (демо)
              </button>
              <button
                type="button"
                className="text-button"
                onClick={() => openAgentWith("Как получить справку об обучении?")}
              >
                Справка задерживается? Спросить UniPulse <ArrowRight size={14} />
              </button>
            </div>
            {certHint && <p className="uc-cert-status">{certHint}</p>}
            <p className="uc-cert-footnote">
              * Средний срок подготовки справки — порядка 3 рабочих дней (демо-памятка).
            </p>
          </div>
        )}

        {section === "grades" && (
          <ul className="uc-grade-list" aria-label="Лента успеваемости (демо)">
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
    <main className="frame main-content uc-page">
      <div className="uc-mode-bar">
        <div className="uc-mode-copy">
          <strong>Демо-интеграция UniPulse в UComplex</strong>
          <span>Выберите вид приложения — на телефоне интерфейс автоматически открывается как мобильное приложение</span>
        </div>
        <div className="uc-device-switch" role="group" aria-label="Формат экрана">
          <button type="button" aria-pressed={device === "phone"} onClick={() => setDevice("phone")}>
            <Smartphone size={15} /> Телефон
          </button>
          <button type="button" aria-pressed={device === "desktop"} onClick={() => setDevice("desktop")}>
            <Monitor size={15} /> ПК
          </button>
        </div>
      </div>

      <div className={`uc-shell ${device === "phone" ? "uc-phone-mode" : ""}`} data-mobile-pane={mobilePane}>
        <div className="uc-phone-chrome" aria-hidden="true">
          <span className="uc-phone-time">16:30</span>
          <span className="uc-phone-pill">ucomplex.org</span>
          <span className="uc-phone-signal">LTE</span>
        </div>

        <aside className="uc-rail" aria-label="Навигация портала UComplex">
          <div className="uc-avatar" title="Демо-студент · Группа ИВТ-201 (ДЕМО)" aria-label="Профиль: Демо-студент">Д</div>
          <nav className="uc-rail-nav">
            {railItems.map(({ id, label, icon: Icon, target }) => {
              const isActive =
                (id === "events" && section === "events") ||
                (id === "disciplines" && section === "disciplines") ||
                (id === "certificates" && section === "certificates") ||
                (id === "grades" && section === "grades");
              return (
                <button
                  key={id}
                  type="button"
                  className={`uc-rail-btn ${isActive ? "uc-rail-active" : ""}`}
                  title={label}
                  aria-label={label}
                  aria-current={isActive ? "page" : undefined}
                  onClick={() => {
                    if (target) setSection(target);
                    setMobilePane("portal");
                  }}
                >
                  <Icon size={20} strokeWidth={1.8} />
                </button>
              );
            })}
          </nav>
          <button
            type="button"
            className={`uc-rail-agent ${mobilePane === "agent" ? "uc-rail-agent-active" : ""}`}
            title="Встроенный агент UniPulse ЧГУ"
            aria-label="Открыть агента UniPulse"
            onClick={() => openAgentWith()}
          >
            <Activity size={19} strokeWidth={2.2} />
            {pendingCount > 0 && <span className="uc-rail-dot">{pendingCount}</span>}
          </button>
        </aside>

        <section className="uc-portal" aria-label="Демо-портал UComplex">
          {portalContent}
        </section>

        <aside className="uc-agent-dock" aria-label="Встроенный виджет UniPulse ЧГУ">
          <header className="uc-agent-header">
            <div className="uc-agent-brand">
              <span className="uc-agent-icon"><Activity size={18} strokeWidth={2.3} /></span>
              <div>
                <strong>UniPulse ЧГУ</strong>
                <small>Встроенный ИИ-помощник</small>
              </div>
            </div>
            <span className="uc-rag-counter" role="status">Решено без тикета (RAG) · {selfServed}</span>
          </header>
          {agentContent}
        </aside>

        <nav className="uc-mobile-bar" aria-label="Мобильная навигация приложения">
          <button type="button" aria-pressed={mobilePane === "portal"} onClick={() => setMobilePane("portal")}>
            <Megaphone size={17} />
            <span>UComplex</span>
          </button>
          <button type="button" aria-pressed={mobilePane === "agent"} onClick={() => setMobilePane("agent")}>
            <Activity size={17} />
            <span>Агент UniPulse</span>
            {pendingCount > 0 && <em className="uc-mobile-badge">{pendingCount}</em>}
          </button>
        </nav>
      </div>
    </main>
  );
}
