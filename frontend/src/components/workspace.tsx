"use client";

import {
  Activity, AlertCircle, ArrowRight, CheckCircle2, LoaderCircle, Mail,
  Radio, RefreshCw, X,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, errorMessage, type IncidentAction } from "@/lib/api";
import { modeLabels } from "@/lib/labels";
import type {
  AnalyticsSummary, DepartmentIn, Health, IncidentDetail, IncidentFilters, LLMSettings,
  IncidentSummary, NotifyRequest, OutboxEmail,
} from "@/lib/types";
import { emailStatuses, OutboxDialog } from "./email-dialogs";
import { ExecutiveDashboard } from "./executive-dashboard";
import { IncidentCard } from "./incident-card";
import { LlmSettingsDialog } from "./llm-settings-dialog";
import { isRecurring, Queue, type QueueFilter } from "./queue";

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

const quickQueries: Record<QueueFilter, IncidentFilters> = {
  all: {},
  critical: { priority: "critical" },
  disputed: {},
  recurring: {},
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
  const [view, setView] = useState<"staff" | "dashboard">("staff");
  const role = "staff" as const;
  const [revision, setRevision] = useState(0);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [overviewError, setOverviewError] = useState("");
  const [health, setHealth] = useState<Health | null>();
  const [llmSettingsOpen, setLlmSettingsOpen] = useState(false);
  const [llmSettings, setLlmSettings] = useState<LLMSettings>();
  const [filters, setFilters] = useState<IncidentFilters>({});
  const [quick, setQuick] = useState<QueueFilter>("all");
  const [search, setSearch] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [filtered, setFiltered] = useState<{ key: string; items: IncidentSummary[] }>();
  const [filterError, setFilterError] = useState<{ key: string; message: string }>();
  const [selection, setSelection] = useState<number | null>(initialIncidentId);
  const [detail, setDetail] = useState<{ id: number; data: IncidentDetail } | null>(null);
  const [detailError, setDetailError] = useState<{ id: number; message: string }>();
  const [notice, setNotice] = useState<Notice | null>(null);
  const [busy, setBusy] = useState("");
  const [actionError, setActionError] = useState("");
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
  const items = quick === "disputed" ? queue.filter((item) => item.has_disputed_links)
    : quick === "recurring" ? queue.filter(isRecurring) : queue;
  const selectedId = selection ?? items[0]?.id ?? null;
  const selectedDetail = detail?.id === selectedId ? detail.data : null;
  const selectedError = detailError?.id === selectedId ? detailError.message : "";
  const summary = overview?.summary;
  const metrics = [
    { label: "Всего проблем", count: summary?.total_incidents, filter: "all" },
    { label: "Срочные сейчас", count: summary && (summary.by_priority.critical ?? 0), filter: "critical" },
    { label: "Повторные волны", count: summary && allIncidents.filter(isRecurring).length, filter: "recurring" },
  ] as const;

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
        setDetail({ id: selectedId, data });
        setDetailError(undefined);
      },
      (error: unknown) => {
        if (!signal.aborted) setDetailError({ id: selectedId, message: errorMessage(error) });
      },
    );
    return () => controller.abort();
  }, [selectedId, revision]);

  function refresh() {
    setRevision((value) => value + 1);
  }

  function openIncident(id: number) {
    setView("staff");
    setSelection(id);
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

  function staffAction(action: IncidentAction) {
    if (!selectedDetail) return Promise.resolve(false);
    setActionError("");
    return perform("Обновляем карточку…", async () => {
      const updated = await api.action(selectedDetail.id, action).catch((error: unknown) => {
        setActionError(errorMessage(error));
        throw error;
      });
      setDetail({ id: updated.id, data: updated });
      setSelection(updated.id);
      setDetailError(undefined);
      refresh();
      const created = action.action === "split_appeal" ? updated.events.at(-1)?.payload.created_incident_id : undefined;
      return { message: actionMessages[action.action], incidentId: typeof created === "number" ? created : undefined };
    });
  }

  function staffClarify(appealId: number, text: string) {
    return perform("Пересчитываем связи…", async () => {
      const result = await api.clarify(appealId, { clarification_text: text, source: "staff_edit" });
      setDetail({ id: result.updated_incident.id, data: result.updated_incident });
      setSelection(result.updated_incident.id);
      setDetailError(undefined);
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
    if (!selectedDetail) return Promise.resolve(false);
    setActionError("");
    return perform("Отправляем письмо…", async () => {
      const email = await api.notify(selectedDetail.id, payload).catch((error: unknown) => {
        setActionError(errorMessage(error));
        throw error;
      });
      return { ...recordEmail(email), message: `${emailStatuses[email.status].label}.` };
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
            <div className="brand-name">UniPulse <span>ЧГУ</span></div>
          </div>
          <nav className="brand-tabs" aria-label="Разделы дашборда">
            <button type="button" aria-pressed={view === "staff"} disabled={Boolean(busy)}
              onClick={() => { setView("staff"); setNotice(null); }}>Службы и деканаты</button>
            <button type="button" aria-pressed={view === "dashboard"} disabled={Boolean(busy)}
              onClick={() => { setView("dashboard"); setNotice(null); }}>Ректорат</button>
          </nav>
          <Link className="brand-link" href="/ucomplex">UComplex (iPhone) ↗</Link>
        </div>
      </header>

      {view === "dashboard" ? (
        <ExecutiveDashboard revision={revision} importing={Boolean(busy)} departments={overview?.departments ?? []} />
      ) : <main className="frame main-content staff-workspace">
        <div className="staff-bar">
          <div className="staff-overview">
            <h1>Службы и деканаты</h1>
            <div className="staff-kpis" role="group" aria-label="Сводка и быстрые фильтры">
              {metrics.map(({ label, count, filter }) => (
                <button key={label} type="button" className={`kpi-pill kpi-${filter}`} disabled={Boolean(busy)}
                  aria-pressed={filter === "all" ? undefined : quick === filter}
                  title={filter === "all" ? "Показать все проблемы" : undefined}
                  onClick={() => {
                    setQuick(quick === filter ? "all" : filter);
                    setSelection(null);
                    setFilters({});
                    setSearch("");
                    setSearchQuery("");
                  }}>
                  {label}: <strong>{count ?? "—"}</strong>
                </button>
              ))}
            </div>
          </div>
          <div className="staff-tools">
            <button type="button" className="button" aria-haspopup="dialog" disabled={Boolean(busy)} onClick={() => setOutboxDialog({})}>
              <Mail size={15} /> Письма ({outbox?.length ?? 0})
            </button>
          </div>
        </div>

        {pageError && (
          <div className="error-bar" role="alert">
            <AlertCircle size={19} /><span>{pageError}</span>
            <button type="button" className="button" onClick={refresh}><RefreshCw size={15} /> Повторить</button>
          </div>
        )}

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
              key={selectedDetail.id}
              detail={selectedDetail}
              role={role}
              departments={overview?.departments ?? []}
              incidents={allIncidents}
              busy={Boolean(busy)}
              actionError={actionError}
              onAction={staffAction}
              onClarify={staffClarify}
              onNotify={notify}
            />
          ) : (
            <section className="panel detail-placeholder" aria-labelledby="placeholder-title">
              <h2 id="placeholder-title">{selectedError ? "Карточка недоступна" : selectedId !== null ? "Загрузка карточки…" : "Выберите проблему"}</h2>
              {selectedError ? (
                <><p role="alert">{selectedError}</p><button className="button" type="button" onClick={refresh}><RefreshCw size={15} /> Повторить</button></>
              ) : selectedId === null ? (
                <p>Выберите обращение из списка слева, чтобы посмотреть детали и отправить уведомление ответственной службе.</p>
              ) : null}
            </section>
          )}
        </div>
      </main>}

      <footer className="frame portal-footer">
        <span className="muted">Чеченский государственный университет им. А. А. Кадырова · Локальный ИИ</span>
        <div className="portal-tools">
          <button type="button" className="text-button" aria-label={provider ? `Модель ИИ: ${modeLabels[provider]}` : "Модель ИИ"}
            aria-haspopup="dialog" onClick={() => setLlmSettingsOpen(true)} disabled={Boolean(busy)}>
            <Radio size={15} /> {provider ? modeLabels[provider] : "Локальный ИИ"}
          </button>
        </div>
      </footer>

      {(busy || notice) && (
        <div className={`toast ${notice?.error ? "toast-error" : ""}`} role={notice?.error ? "alert" : "status"}>
          {busy ? <LoaderCircle size={19} className="spinner" /> : notice?.error ? <AlertCircle size={19} /> : <CheckCircle2 size={19} />}
          <span>{busy || notice?.message}</span>
          {notice?.incidentId !== undefined && (
            <button type="button" className="text-button" onClick={() => openIncident(notice.incidentId!)}>
              Открыть проблему <ArrowRight size={15} />
            </button>
          )}
          {notice?.emailId !== undefined && (
            <button type="button" className="text-button" onClick={() => setOutboxDialog({ emailId: notice.emailId })}>
              Посмотреть письмо <ArrowRight size={15} />
            </button>
          )}
          {!busy && <button type="button" className="icon-button" aria-label="Закрыть уведомление" onClick={() => setNotice(null)}><X size={16} /></button>}
        </div>
      )}

      {view === "staff" && outboxDialog && (
        <OutboxDialog emails={outbox} initialEmailId={outboxDialog.emailId} error={outboxError}
          onRetry={refresh} onClose={() => setOutboxDialog(undefined)} onOpenIncident={openIncident} />
      )}

      {llmSettingsOpen && (
        <LlmSettingsDialog onClose={() => setLlmSettingsOpen(false)} onUpdate={setLlmSettings} />
      )}
    </>
  );
}
