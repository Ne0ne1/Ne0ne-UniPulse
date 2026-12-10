"use client";

import {
  Activity, AlertCircle, ArrowRight, CheckCircle2, Files, Layers3, Link2, LoaderCircle,
  Network, Radio, RefreshCw, ShieldAlert, X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, errorMessage, type ImportSource, type IncidentAction } from "@/lib/api";
import { modeLabels } from "@/lib/labels";
import type {
  AnalyticsSummary, DepartmentIn, DisputedAppeal, Health, IncidentDetail, IncidentFilters, LLMSettings,
  IncidentSummary, NotifyRequest, OutboxEmail, PrivacyRole,
} from "@/lib/types";
import { BenchmarkView } from "./benchmark-view";
import { emailStatuses, OutboxDialog } from "./email-dialogs";
import { ExecutiveDashboard } from "./executive-dashboard";
import { ImportBar } from "./import-bar";
import { IncidentCard } from "./incident-card";
import { LlmSettingsDialog } from "./llm-settings-dialog";
import { Modal } from "./modal";
import { Queue, type QuickFilter } from "./queue";
import { UComplexDemo } from "./ucomplex-demo";

type Overview = {
  incidents: IncidentSummary[];
  summary: AnalyticsSummary;
  departments: DepartmentIn[];
};

type Notice = {
  message: string;
  error?: boolean;
  incidentId?: number;
  emailId?: number;
};

const privacyRoles: Record<PrivacyRole, string> = {
  staff: "Сотрудник",
  executive: "Руководство",
  student: "Студент",
};

const metrics = [
  { key: "total_appeals", label: "Обращений", icon: Files },
  { key: "total_incidents", label: "Инцидентов", icon: Activity },
  { key: "grouped_incidents", label: "Групп >1", icon: Layers3 },
  { key: "safety_critical_incidents", label: "CRITICAL", icon: ShieldAlert },
  { key: "disputed_incidents", label: "Спорных связей", icon: Link2 },
] as const;

const quickQueries: Record<QuickFilter, IncidentFilters> = {
  all: {},
  groups: { only_groups: true },
  critical: { priority: "critical" },
  disputed: {},
  faq: { intent_type: "faq" },
  delay: { intent_type: "process_delay" },
  suggestion: { intent_type: "suggestion" },
};

const actionMessages: Record<IncidentAction["action"], string> = {
  confirm: "Проблема подтверждена.",
  split_appeal: "Обращение отделено в новую проблему.",
  merge_into: "Проблемы объединены.",
  route: "Проблема передана в подразделение.",
  status_change: "Статус обновлён.",
  reopen: "Проблема открыта повторно.",
  escalate: "Эскалация зарегистрирована.",
};

export function Workspace({ initialIncidentId }: { initialIncidentId: number | null }) {
  const [view, setView] = useState<"staff" | "ucomplex" | "dashboard" | "benchmark">("staff");
  const [role, setRole] = useState<PrivacyRole>("staff");
  const [disputed, setDisputed] = useState<DisputedAppeal[]>();
  const [disputedError, setDisputedError] = useState("");
  const [demoBusy, setDemoBusy] = useState(false);
  const [selfServed, setSelfServed] = useState(0);
  const [revision, setRevision] = useState(0);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [overviewError, setOverviewError] = useState("");
  const [health, setHealth] = useState<Health | null>();
  const [llmSettingsOpen, setLlmSettingsOpen] = useState(false);
  const [llmSettings, setLlmSettings] = useState<LLMSettings>();
  const [filters, setFilters] = useState<IncidentFilters>({});
  const [quick, setQuick] = useState<QuickFilter>("all");
  const [search, setSearch] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [filtered, setFiltered] = useState<{ key: string; items: IncidentSummary[] }>();
  const [filterError, setFilterError] = useState<{ key: string; message: string }>();
  const [selection, setSelection] = useState<number | null>(initialIncidentId);
  const [detail, setDetail] = useState<{ id: number; role: PrivacyRole; data: IncidentDetail } | null>(null);
  const [detailError, setDetailError] = useState<{ id: number; role: PrivacyRole; message: string }>();
  const [notice, setNotice] = useState<Notice | null>(null);
  const [busy, setBusy] = useState("");
  const [actionError, setActionError] = useState("");
  const [resetOpen, setResetOpen] = useState(false);
  const [outbox, setOutbox] = useState<OutboxEmail[]>();
  const [outboxError, setOutboxError] = useState("");
  const [outboxDialog, setOutboxDialog] = useState<{ emailId?: number }>();
  const operation = useRef(false);

  const query = useMemo(() => ({ ...filters, ...quickQueries[quick], search: searchQuery }), [filters, quick, searchQuery]);
  const queryKey = JSON.stringify(query);
  const hasServerFilters = Object.values(query).some(Boolean);
  const allIncidents = overview?.incidents ?? [];
  const categories = Object.keys(overview?.summary.by_category ?? {}).sort((a, b) => a.localeCompare(b, "ru"));
  const queueFilterError = hasServerFilters && filterError?.key === queryKey ? filterError.message : "";
  const filterLoading = search.trim() !== searchQuery || (hasServerFilters && filtered?.key !== queryKey && !queueFilterError);
  const queue = hasServerFilters ? (filtered?.key === queryKey ? filtered.items : []) : allIncidents;
  const items = quick === "disputed" ? queue.filter((item) => item.has_disputed_links) : queue;
  const selectedId = selection ?? items[0]?.id ?? null;
  const selectedDetail = detail?.id === selectedId && detail.role === role ? detail.data : null;
  const selectedError = detailError?.id === selectedId && detailError.role === role ? detailError.message : "";
  const pendingCount = disputed?.length ?? 0;

  useEffect(() => {
    let controller: AbortController | undefined;
    function loadDisputed() {
      controller?.abort();
      controller = new AbortController();
      const { signal } = controller;
      void api.disputed(signal).then(
        (items) => {
          if (signal.aborted) return;
          setDisputed(items);
          setDisputedError("");
        },
        (error: unknown) => {
          if (!signal.aborted) setDisputedError(errorMessage(error));
        },
      );
    }
    loadDisputed();
    const timer = window.setInterval(loadDisputed, 5000);
    return () => {
      window.clearInterval(timer);
      controller?.abort();
    };
  }, [revision, view]);

  useEffect(() => {
    const timeout = window.setTimeout(() => setSearchQuery(search.trim()), 250);
    return () => window.clearTimeout(timeout);
  }, [search]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    void api.health(signal).then(setHealth, () => {
      if (!signal.aborted) setHealth(null);
    });
    void Promise.all([api.incidents({}, signal), api.summary(signal), api.departments(signal)]).then(
      ([incidents, summary, departments]) => {
        if (signal.aborted) return;
        setOverview({ incidents, summary, departments });
        setOverviewError("");
      },
      (error: unknown) => {
        if (!signal.aborted) setOverviewError(errorMessage(error));
      },
    );

    return () => controller.abort();
  }, [revision]);

  useEffect(() => {
    if (role !== "staff" || view !== "staff") return;
    const controller = new AbortController();
    const { signal } = controller;
    void api.outbox(signal).then(
      (emails) => {
        if (signal.aborted) return;
        setOutbox(emails);
        setOutboxError("");
      },
      (error: unknown) => {
        if (!signal.aborted) setOutboxError(errorMessage(error));
      },
    );
    return () => controller.abort();
  }, [revision, role, view, outboxDialog]);

  useEffect(() => {
    if (!hasServerFilters) return;
    const controller = new AbortController();
    const { signal } = controller;
    void api.incidents(query, signal).then(
      (items) => {
        if (signal.aborted) return;
        setFiltered({ key: queryKey, items });
        setFilterError(undefined);
      },
      (error: unknown) => {
        if (!signal.aborted) setFilterError({ key: queryKey, message: errorMessage(error) });
      },
    );
    return () => controller.abort();
  }, [hasServerFilters, query, queryKey, revision]);

  useEffect(() => {
    if (selectedId === null) return;
    const controller = new AbortController();
    const { signal } = controller;

    void api.incident(selectedId, role, signal).then(
      (data) => {
        if (signal.aborted) return;
        setDetail({ id: selectedId, role, data });
        setDetailError(undefined);
      },
      (error: unknown) => {
        if (!signal.aborted) setDetailError({ id: selectedId, role, message: errorMessage(error) });
      },
    );
    return () => controller.abort();
  }, [selectedId, role, revision]);

  function refresh() {
    setRevision((value) => value + 1);
  }

  function openIncident(id: number, currentDetail?: IncidentDetail) {
    setView("staff");
    setSelection(id);
    if (currentDetail && role === "staff") setDetail({ id, role, data: currentDetail });
    setOutboxDialog(undefined);
    setFilters({});
    setQuick("all");
    setSearch("");
    setSearchQuery("");
    setNotice(null);
    setActionError("");
    setDetailError(undefined);
    window.scrollTo(0, 0);
  }

  function switchRole(nextRole: PrivacyRole) {
    if (nextRole === role) return;
    setRole(nextRole);
    setSelection(selectedId);
    setNotice(null);
    setActionError("");
    setSearch("");
    setSearchQuery("");
    setFilters({});
    setQuick("all");
  }

  async function perform(label: string, operationFn: () => Promise<Notice>): Promise<boolean> {
    if (operation.current) return false;
    operation.current = true;
    setBusy(label);
    setNotice(null);
    try {
      setNotice(await operationFn());
      return true;
    } catch (error) {
      setNotice({ message: errorMessage(error), error: true });
      return false;
    } finally {
      operation.current = false;
      setBusy("");
    }
  }

  function importCsv(source: ImportSource) {
    return perform("Импортируем обращения…", async () => {
      const result = await api.importCsv(source);
      if (result.imported > 0) setSelection(null);
      refresh();
      return { message: `Импортировано: ${result.imported}, пропущено дублей: ${result.skipped_duplicates}, время: ${result.elapsed_ms} мс` };
    });
  }

  function reset() {
    setResetOpen(false);
    return perform("Сбрасываем стенд…", async () => {
      await api.reset();
      setSelection(null);
      setDetail(null);
      setOverview(null);
      setFiltered(undefined);
      setOutbox([]);
      setFilters({});
      setQuick("all");
      setSearch("");
      setSearchQuery("");
      refresh();
      return { message: "Стенд сброшен. Подразделения и база знаний сохранены." };
    });
  }

  function staffAction(action: IncidentAction) {
    if (role !== "staff" || !selectedDetail) return Promise.resolve(false);
    setActionError("");
    return perform("Обновляем карточку…", async () => {
      const updated = await api.action(selectedDetail.id, action).catch((error: unknown) => {
        setActionError(errorMessage(error));
        throw error;
      });
      setDetail({ id: updated.id, role, data: updated });
      setSelection(updated.id);
      setDetailError(undefined);
      refresh();
      const created = action.action === "split_appeal" ? updated.events.at(-1)?.payload.created_incident_id : undefined;
      return { message: actionMessages[action.action], incidentId: typeof created === "number" ? created : undefined };
    });
  }

  function staffClarify(appealId: number, text: string) {
    if (role !== "staff") return Promise.resolve(false);
    return perform("Пересчитываем связи…", async () => {
      const result = await api.clarify(appealId, { clarification_text: text, source: "staff_edit" });
      setDetail({ id: result.updated_incident.id, role, data: result.updated_incident });
      setSelection(result.updated_incident.id);
      setDetailError(undefined);
      setDisputed((items) => items?.filter((item) => item.appeal_id !== appealId ||
        result.updated_incident.appeals.some((appeal) => appeal.id === appealId && appeal.is_disputed)));
      refresh();
      document.getElementById("incident-title")?.scrollIntoView({ block: "start" });
      return { message: result.explanation, incidentId: result.created_incident?.id };
    });
  }

  function recordEmail(email: OutboxEmail) {
    setOutbox((items) => items ? [email, ...items.filter(({ id }) => id !== email.id)] : items);
    refresh();
    return { emailId: email.id, error: email.status === "failed" };
  }

  function notify(payload: NotifyRequest) {
    if (role !== "staff" || !selectedDetail) return Promise.resolve(false);
    setActionError("");
    return perform("Регистрируем уведомление…", async () => {
      const email = await api.notify(selectedDetail.id, payload).catch((error: unknown) => {
        setActionError(errorMessage(error));
        throw error;
      });
      return { ...recordEmail(email), message: `${emailStatuses[email.status].label}. Письмо доступно в журнале.` };
    });
  }

  function simulateSla() {
    if (role !== "staff" || !selectedDetail || selectedId === null) return;
    void perform("Моделируем нарушение SLA…", async () => {
      const { incident, notification, sla_note } = await api.simulateSla(selectedDetail.id);
      setDetail({ id: selectedId, role, data: incident });
      return { ...recordEmail(notification), message: `${sla_note} ${emailStatuses[notification.status].label}.` };
    });
  }

  function exportFile(format: "csv" | "json") {
    return perform("Готовим файл…", async () => {
      await api.exportIncidents(format);
      return { message: `Файл ${format.toUpperCase()} выгружен.` };
    });
  }

  const pageError = overviewError || queueFilterError;
  const provider = llmSettings?.provider ?? health?.llm_mode;
  return (
    <>
      <header className="brand-header">
        <div className="frame brand-content flex items-center justify-between">
          <div className="brand-lockup">
            <span className="brand-mark"><Activity size={26} strokeWidth={2.2} aria-hidden="true" /></span>
            <div className="brand-name">UniPulse <span>ЧГУ</span><small>Цифровой пульс университета</small></div>
          </div>
          <nav className="brand-tabs" aria-label="Режим работы">
            <button type="button" aria-pressed={view === "staff"} disabled={Boolean(busy) || demoBusy}
              onClick={() => { setView("staff"); setNotice(null); }}>Очередь проблем</button>
            <button type="button" aria-pressed={view === "ucomplex"} disabled={Boolean(busy) || demoBusy}
              onClick={() => { setView("ucomplex"); setNotice(null); }}>Демо UComplex
              {pendingCount > 0 && <span className="brand-tab-count" aria-label={`Активных уточнений: ${pendingCount}`}>{pendingCount}</span>}
            </button>
            <button type="button" aria-pressed={view === "dashboard"} disabled={Boolean(busy) || demoBusy}
              onClick={() => { setView("dashboard"); setNotice(null); }}>Дашборд</button>
            <button type="button" aria-pressed={view === "benchmark"} disabled={Boolean(busy) || demoBusy}
              onClick={() => { setView("benchmark"); setNotice(null); }}>Бенчмарк</button>
          </nav>
          <div className="brand-status" aria-live="polite">
            <span className="api-pill" data-state={health?.status ?? (health === null ? "offline" : "pending")}>
              <span /> {health ? "API OK" : health === null ? "API недоступен" : "Проверка API"}
            </span>
            <button type="button" className="mode-pill" aria-haspopup="dialog"
              onClick={() => setLlmSettingsOpen(true)} disabled={Boolean(busy) || demoBusy}>
              <Radio size={15} /> {provider ? modeLabels[provider] : "Провайдер ИИ"}
            </button>
          </div>
        </div>
      </header>

      {view === "ucomplex" ? (
        <UComplexDemo disputed={disputed} disputedError={disputedError} selfServed={selfServed}
          onSelfServed={() => setSelfServed((value) => value + 1)}
          onBusyChange={setDemoBusy} onRefresh={refresh} onOpenIncident={(id, currentDetail) => {
            setRole("staff");
            openIncident(id, currentDetail);
          }} />
      ) : view === "dashboard" ? (
        <ExecutiveDashboard revision={revision} importing={Boolean(busy)}
          onImportDemo={() => void importCsv({ demo: 350 })} />
      ) : view === "benchmark" ? <BenchmarkView /> : <main className="frame main-content">
        <div className="workspace-title">
          <div>
            <h1>Рабочее место сотрудника</h1>
            <p>Разбор обращений и маршрутизация проблем университета</p>
          </div>
          <div className="privacy-switch" role="group" aria-label="Роль просмотра">
            {(Object.keys(privacyRoles) as PrivacyRole[]).map((value) => (
              <button type="button" key={value} aria-pressed={role === value} disabled={Boolean(busy)} onClick={() => switchRole(value)}>
                {privacyRoles[value]}
              </button>
            ))}
          </div>
        </div>

        {role === "staff" && (
          <ImportBar busy={Boolean(busy)} onImport={importCsv} onReset={() => setResetOpen(true)}
            onExport={(format) => void exportFile(format)} emailCount={outbox?.length}
            onOutbox={() => setOutboxDialog({})} />
        )}

        {pageError && (
          <div className="error-bar" role="alert">
            <AlertCircle size={19} /><span>{pageError}</span>
            <button type="button" className="button" onClick={refresh}><RefreshCw size={15} /> Повторить</button>
          </div>
        )}

        {role !== "student" && <ul className="metrics grid gap-3" aria-label="Сводка стенда">
          {metrics.map(({ key, label, icon: Icon }) => (
            <li className={`metric metric-${key}`} key={key}>
              <span className="metric-icon"><Icon size={20} aria-hidden="true" /></span>
              <div><span className="metric-label">{label}</span><strong>{overview
                ? (key === "safety_critical_incidents" ? overview.summary.by_priority.critical ?? 0 : overview.summary[key])
                : "—"}</strong></div>
            </li>
          ))}
        </ul>}

        <div className="workspace-grid grid items-start gap-4">
          <Queue
            items={items}
            role={role}
            selected={selectedDetail?.id ?? selectedId}
            total={allIncidents.length}
            loading={(!overview && !overviewError) || filterLoading}
            search={search}
            filters={filters}
            quick={quick}
            categories={categories}
            departments={overview?.departments ?? []}
            onSelect={(id) => { setSelection(id); setDetailError(undefined); setActionError(""); }}
            onQuick={(value) => { setQuick(value); setSelection(null); }}
            onSearch={(value) => { setSearch(value); setSelection(null); }}
            onFilter={(value) => { setFilters(value); setSelection(null); }}
          />
          {selectedDetail ? (
            <IncidentCard
              key={`${selectedDetail.id}:${role}`}
              detail={selectedDetail}
              role={role}
              departments={overview?.departments ?? []}
              incidents={allIncidents}
              busy={Boolean(busy)}
              actionError={actionError}
              onAction={staffAction}
              onClarify={staffClarify}
              onNotify={notify}
              onSla={simulateSla}
            />
          ) : (
            <section className="panel detail-placeholder" aria-labelledby="placeholder-title">
              <div className="placeholder-icon"><Network size={41} strokeWidth={1.5} aria-hidden="true" /></div>
              <h2 id="placeholder-title">{selectedError ? "Карточка недоступна" : selectedId !== null ? "Загрузка карточки…" : "Карточка проблемы"}</h2>
              {selectedError ? (
                <><p role="alert">{selectedError}</p><button className="button" type="button" onClick={refresh}><RefreshCw size={15} /> Повторить</button></>
              ) : selectedId === null ? (
                <p>{allIncidents.length > 0 ? "Выберите проблему из очереди или измените фильтры." : "Загрузите CSV или запустите демо, чтобы увидеть обращения и связи между ними."}</p>
              ) : null}
            </section>
          )}
        </div>
      </main>}

      {(busy || notice) && (
        <div className={`toast ${notice?.error ? "toast-error" : ""}`} role={notice?.error ? "alert" : "status"}>
          {busy ? <LoaderCircle size={19} className="spinner" /> : notice?.error ? <AlertCircle size={19} /> : <CheckCircle2 size={19} />}
          <span>{busy || notice?.message}</span>
          {notice?.incidentId !== undefined && (
            <button type="button" className="text-button" onClick={() => openIncident(notice.incidentId!)}>
              Открыть новую проблему <ArrowRight size={15} />
            </button>
          )}
          {role === "staff" && notice?.emailId !== undefined && (
            <button type="button" className="text-button" onClick={() => setOutboxDialog({ emailId: notice.emailId })}>
              Открыть журнал <ArrowRight size={15} />
            </button>
          )}
          {!busy && <button type="button" className="icon-button" aria-label="Закрыть уведомление" onClick={() => setNotice(null)}><X size={16} /></button>}
        </div>
      )}

      {view === "staff" && role === "staff" && outboxDialog && (
        <OutboxDialog emails={outbox} initialEmailId={outboxDialog.emailId} error={outboxError}
          onRetry={refresh} onClose={() => setOutboxDialog(undefined)} onOpenIncident={openIncident} />
      )}

      {llmSettingsOpen && (
        <LlmSettingsDialog onClose={() => setLlmSettingsOpen(false)} onUpdate={setLlmSettings} />
      )}

      {resetOpen && (
        <Modal title="Сбросить стенд" onClose={() => setResetOpen(false)}>
          <div className="modal-form">
            <p>Все обращения, карточки проблем и история действий будут удалены. Подразделения и база знаний сохранятся.</p>
            <div className="modal-actions">
              <button type="button" className="button" onClick={() => setResetOpen(false)}>Отмена</button>
              <button type="button" className="button primary" onClick={() => void reset()}>Сбросить стенд</button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}
