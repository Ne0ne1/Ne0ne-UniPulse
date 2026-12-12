"use client";

import { Activity, ChevronDown, LogOut, UserRound } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ExecutiveDashboard } from "@/components/executive-dashboard";
import { staffAuth, staffClient, StaffApiError, staffError } from "@/lib/staff-api";
import type {
  CaseDetail, CaseItem, Completion, DepartmentQueueData, LoginInput, MyCasesData, Period, StaffOptions,
  StaffProfile, StaffSession, TeamOverview,
} from "@/lib/staff-api";
import { CaseView } from "./case-view";
import { DepartmentQueue } from "./department-queue";
import { ExecutiveInbox } from "./executive-inbox";
import { ExecutiveTeam, type TeamSelection } from "./executive-team";
import { LoginScreen } from "./login-screen";
import { MyCases } from "./my-cases";
import { PostClosePanel } from "./post-close-panel";
import { Back, Feedback, Loading, staffRoleLabels } from "./ui";
import { useStaffResource, useStaffUpdates } from "./workspace-state";

const sessionKey = "unipulse.staff-session";
const sectionLabels = {
  queue: "Очередь отдела",
  my: "Мои дела",
  team: "Команда",
  inbox: "Обращения мне",
  analytics: "Аналитика ИИ",
};
type Section = keyof typeof sectionLabels;
type Route = { section: Section; incident?: number };
type WorkspaceResult =
  | { kind: "queue"; data: DepartmentQueueData }
  | { kind: "my"; data: MyCasesData }
  | { kind: "team"; data: TeamOverview }
  | { kind: "inbox"; data: CaseItem[] }
  | { kind: "case"; data: CaseDetail }
  | { kind: "analytics" };

type SessionState =
  | { phase: "loading" | "login" }
  | { phase: "retry"; error: string }
  | { phase: "ready"; session: StaffSession };

const employeeSections = ["queue", "my"] as const;
const executiveSections = ["team", "inbox", "analytics"] as const;
const teamLabels = { rector: "Институты и кампус", vice_rector: "Моё направление", director: "Службы", employee: "Команда" };

function sections(profile: StaffProfile): readonly Section[] {
  return profile.role === "employee" ? employeeSections : executiveSections;
}

function readRoute(profile: StaffProfile): Route {
  const params = new URLSearchParams(window.location.search);
  const allowed = sections(profile);
  const requested = params.get("view") as Section | null;
  const rawId = params.get("incident");
  const incident = rawId && /^[1-9]\d*$/.test(rawId) ? Number(rawId) : 0;
  const validIncident = incident > 0 && Number.isSafeInteger(incident);
  const defaultSection = validIncident && profile.role !== "employee" ? "inbox" : allowed[0];
  const section = requested && allowed.includes(requested) ? requested : defaultSection;
  return { section, incident: validIncident ? incident : undefined };
}

function Brand({ onHome }: { onHome?: () => void }) {
  return <Link className="staff-brand" href="/" aria-label="UniPulse ЧГУ" onClick={(event) => {
    if (!onHome || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    event.preventDefault();
    onHome();
  }}>
    <span className="staff-brand-mark"><Activity size={21} strokeWidth={2.2} aria-hidden="true" /></span>
    <strong>UniPulse <span>ЧГУ</span></strong>
  </Link>;
}

function PortalHeader({ profile, options, selected, onNavigate, onSwitch, onLogout }: {
  profile?: StaffProfile;
  options?: StaffOptions;
  selected?: Section;
  onNavigate?: (section: Section) => void;
  onSwitch?: () => void;
  onLogout?: () => void;
}) {
  const menu = useRef<HTMLDetailsElement>(null);
  const scope = profile && (profile.role === "employee"
    ? options?.departments.find(({ id }) => id === profile.department_id)?.name ?? profile.department_id
    : profile.direction
      ? options?.executive_roles.find(({ role }) => role === profile.role)?.directions.find(({ id }) => id === profile.direction)?.name ?? staffRoleLabels[profile.role]
      : staffRoleLabels[profile.role]);

  return <header className="staff-topbar">
    <div className="staff-topbar-inner">
      <Brand onHome={profile && onNavigate ? () => onNavigate(sections(profile)[0]) : undefined} />
      {profile && <>
        <nav className="staff-nav" aria-label="Рабочее место">
          {sections(profile).map((section) => <button key={section} type="button" aria-current={selected === section ? "page" : undefined} onClick={() => onNavigate?.(section)}>{section === "team" ? teamLabels[profile.role] : sectionLabels[section]}</button>)}
        </nav>
        <details ref={menu} className="staff-profile" onKeyDown={(event) => {
          if (event.key === "Escape" && menu.current) {
            menu.current.open = false;
            menu.current.querySelector("summary")?.focus();
          }
        }}>
          <summary aria-label={`Профиль: ${profile.full_name}`}>
            <span className="staff-avatar" aria-hidden="true">{profile.full_name.split(/\s+/).slice(0, 2).map((name) => name[0]).join("")}</span>
            <span className="staff-profile-name"><strong>{profile.full_name}</strong><small>{scope}</small></span>
            <ChevronDown size={16} aria-hidden="true" />
          </summary>
          <div className="staff-profile-menu">
            <button type="button" onClick={() => { if (menu.current) menu.current.open = false; onSwitch?.(); }}>
              <UserRound size={17} aria-hidden="true" />Сменить профиль
            </button>
            <button type="button" onClick={() => { if (menu.current) menu.current.open = false; onLogout?.(); }}>
              <LogOut size={17} aria-hidden="true" />Выйти
            </button>
          </div>
        </details>
      </>}
    </div>
  </header>;
}

const returnLabels: Record<Section, string> = {
  queue: "Вернуться в очередь",
  my: "Вернуться к моим делам",
  team: "Вернуться к обзору",
  inbox: "Вернуться в приёмную",
  analytics: "Вернуться к аналитике",
};

function Workspace({ session, options, onUnauthorized, onSwitch, onLogout }: {
  session: StaffSession;
  options?: StaffOptions;
  onUnauthorized: () => void;
  onSwitch: () => void;
  onLogout: () => void;
}) {
  const { profile, token } = session;
  const [route, setRoute] = useState<Route>(() => readRoute(profile));
  const [period, setPeriod] = useState<Period>("all");
  const [teamSelection, setTeamSelection] = useState<TeamSelection>();
  const [completion, setCompletion] = useState<Completion>();
  const [claimedCase, setClaimedCase] = useState<CaseDetail>();
  const [pendingClaim, setPendingClaim] = useState<number | null>(null);
  const [releasing, setReleasing] = useState(false);
  const [releasedId, setReleasedId] = useState<number>();
  const [claimProblem, setClaimProblem] = useState<{ text: string; calm: boolean }>();
  const claimLock = useRef(false);
  const releaseLock = useRef(false);

  const { revision, sync, refresh, changed } = useStaffUpdates(token);
  const client = useMemo(() => staffClient(token, onUnauthorized), [token, onUnauthorized]);
  const departments = options?.departments ?? [];
  const teamTitle = profile.role === "vice_rector"
    ? profile.direction === "finance" ? "Финансы и администрирование" : "Инфраструктура и эксплуатация"
    : teamLabels[profile.role];

  useEffect(() => {
    const pop = () => {
      setRoute(readRoute(profile));
      setCompletion(undefined);
      setClaimedCase(undefined);
      setClaimProblem(undefined);
      setReleasedId(undefined);
    };
    window.addEventListener("popstate", pop);
    return () => window.removeEventListener("popstate", pop);
  }, [profile]);

  function navigate(next: Route, preserveCompletion = false) {
    const params = new URLSearchParams();
    if (next.section !== sections(profile)[0] || next.incident) params.set("view", next.section);
    if (next.incident) params.set("incident", String(next.incident));
    const query = params.toString();
    const href = query ? `/?${query}` : "/";
    if (window.location.pathname + window.location.search !== href) window.history.pushState(null, "", href);
    setRoute(next);
    if (!preserveCompletion) {
      setClaimedCase(undefined);
      setCompletion(undefined);
    }
    setClaimProblem(undefined);
    setReleasedId(undefined);
    window.scrollTo({ top: 0 });
  }

  async function claim(id: number, section: Section) {
    if (claimLock.current) return;
    claimLock.current = true;
    const startingUrl = window.location.href;
    setPendingClaim(id);
    setClaimProblem(undefined);
    setReleasedId(undefined);
    try {
      const updated = await client.claim(id);
      if (window.location.href === startingUrl) {
        setClaimedCase(updated);
        navigate({ section, incident: id }, true);
      }
      changed();
    } catch (failure) {
      const conflict = failure instanceof StaffApiError && failure.status === 409;
      if (window.location.href === startingUrl) setClaimProblem({ text: staffError(failure), calm: conflict });
      if (conflict) refresh();
    } finally {
      claimLock.current = false;
      setPendingClaim(null);
    }
  }

  async function release(id: number) {
    if (releaseLock.current) return;
    releaseLock.current = true;
    const startingUrl = window.location.href;
    setReleasing(true);
    setClaimProblem(undefined);
    try {
      await client.releaseCase(id);
      if (window.location.href === startingUrl && readRoute(profile).incident === id) setReleasedId(id);
      changed();
    } catch (failure) {
      if (window.location.href === startingUrl) setClaimProblem({ text: staffError(failure), calm: true });
      refresh();
    } finally {
      releaseLock.current = false;
      setReleasing(false);
    }
  }

  const { incident, section } = route;
  const load = useCallback(async (signal: AbortSignal): Promise<WorkspaceResult> => {
    if (incident) return { kind: "case", data: await client.case(incident, signal) };
    if (section === "queue") return { kind: "queue", data: await client.queue(signal) };
    if (section === "my") return { kind: "my", data: await client.myCases(signal) };
    if (section === "inbox") return { kind: "inbox", data: await client.inbox(signal) };
    if (section === "analytics") {
      await client.me(signal);
      return { kind: "analytics" };
    }
    return { kind: "team", data: await client.team(period, signal) };
  }, [client, incident, section, period]);
  const routeKey = JSON.stringify([incident, section, section === "team" && period]);
  const resource = useStaffResource(routeKey, revision, load);
  const result = resource.data;
  const caseDetail = result?.kind === "case" ? result.data : !resource.error && claimedCase?.id === incident ? claimedCase : undefined;
  const openCase = (id: number) => navigate({ section, incident: id });

  return <>
    <PortalHeader profile={profile} options={options} selected={section}
      onNavigate={(target) => {
        if (target === "team") setTeamSelection(undefined);
        navigate({ section: target });
      }}
      onSwitch={onSwitch} onLogout={onLogout} />
    <main className="staff-main" id="staff-main">
      {resource.error && !completion && <Feedback text={resource.error} retry={resource.retry} />}
      {claimProblem && !claimProblem.calm && <Feedback text={claimProblem.text} />}
      {incident && completion?.case.id === incident
        ? <PostClosePanel key={incident} result={completion} returnLabel={returnLabels[section]} onReturn={() => navigate({ section })}
          onSave={(answers) => client.postClose(incident, answers)} />
        : incident && caseDetail
          ? <CaseView key={incident} item={caseDetail} profile={profile} departments={departments} api={client}
            returnLabel={returnLabels[section]} onReturn={() => navigate({ section })}
            onClaim={() => void claim(incident, section)} claiming={pendingClaim !== null}
            released={releasedId === incident}
            conflict={claimProblem?.calm ? claimProblem.text : undefined}
            onComplete={(response) => {
              if (readRoute(profile).incident === incident) {
                setCompletion(response);
                window.scrollTo({ top: 0 });
              }
            }}
            onChange={changed} onExpired={refresh} onRelease={(id) => void release(id)} releasing={releasing} />
          : <>
            {incident && <Back onClick={() => navigate({ section })}>{returnLabels[section]}</Back>}
            {result?.kind === "queue" && <DepartmentQueue queue={result.data} sync={sync} userId={profile.user_id}
              conflict={claimProblem?.calm ? claimProblem.text : undefined}
              onOpen={openCase} onClaim={(id) => void claim(id, "queue")} pendingClaim={pendingClaim}
              onRelease={(id) => void release(id)} releasing={releasing} onExpired={refresh} />}
            {result?.kind === "my" && <MyCases result={result.data} departments={departments} onOpen={openCase}
              onOpenRecurrence={(id) => navigate({ section: "queue", incident: id })}
              onRelease={(id) => void release(id)} releasing={releasing} onExpired={refresh}
              conflict={claimProblem?.calm ? claimProblem.text : undefined} />}
            {result?.kind === "inbox" && <ExecutiveInbox items={result.data} onOpen={openCase} />}
            {!incident && section === "team" && <ExecutiveTeam
              result={result?.kind === "team" ? result.data : undefined} period={period} onPeriod={setPeriod}
              title={teamTitle} api={client} revision={revision} onOpen={openCase}
              selection={teamSelection} onSelect={setTeamSelection} />}
            {result?.kind === "analytics" && <div className="staff-analytics">
              <ExecutiveDashboard embedded revision={revision} departments={departments} />
            </div>}
            {!result && !resource.error && <Loading />}
          </>}
    </main>
  </>;
}

export function StaffPortal() {
  const [state, setState] = useState<SessionState>({ phase: "loading" });
  const [restoration, setRestoration] = useState(0);
  const [switching, setSwitching] = useState(false);
  const [notice, setNotice] = useState("");
  const options = useStaffResource("staff-options", 0, staffAuth.options);

  useEffect(() => {
    const controller = new AbortController();
    const token = sessionStorage.getItem(sessionKey);
    async function restore() {
      if (!token) {
        setState({ phase: "login" });
        return;
      }
      try {
        const profile = await staffAuth.me(token, controller.signal);
        if (!controller.signal.aborted) setState({ phase: "ready", session: { token, profile, is_demo_session: true } });
      } catch (failure) {
        if (controller.signal.aborted) return;
        if (failure instanceof StaffApiError && failure.status === 401) {
          sessionStorage.removeItem(sessionKey);
          setNotice(failure.message);
          setState({ phase: "login" });
        } else {
          setState({ phase: "retry", error: staffError(failure) });
        }
      }
    }

    void Promise.resolve().then(() => { if (!controller.signal.aborted) void restore(); });
    return () => controller.abort();
  }, [restoration]);

  const token = state.phase === "ready" ? state.session.token : null;
  const expire = useCallback(() => {
    if (!token || sessionStorage.getItem(sessionKey) !== token) return;
    sessionStorage.removeItem(sessionKey);
    setSwitching(false);
    setNotice("Сессия закончилась. Войдите снова.");
    setState({ phase: "login" });
  }, [token]);

  async function signIn(input: LoginInput) {
    const signedIn = await staffAuth.login(input);
    sessionStorage.setItem(sessionKey, signedIn.token);
    if (switching) window.history.replaceState(null, "", "/");
    setState({ phase: "ready", session: signedIn });
    setSwitching(false);
    setNotice("");
    if (token) void staffAuth.logout(token).catch(() => undefined);
    window.scrollTo({ top: 0 });
  }

  function logout() {
    sessionStorage.removeItem(sessionKey);
    window.history.replaceState(null, "", "/");
    setState({ phase: "login" });
    setNotice("");
    if (token) void staffAuth.logout(token).catch((failure: unknown) => {
      if (!sessionStorage.getItem(sessionKey) && !(failure instanceof StaffApiError && failure.status === 401)) {
        setNotice("Вкладка вышла из профиля. Сервер не подтвердил завершение сессии.");
      }
    });
  }

  return <div className="staff-portal">
    {state.phase === "ready" && !switching
      ? <Workspace key={state.session.token} session={state.session} options={options.data} onUnauthorized={expire}
        onSwitch={() => { setSwitching(true); window.scrollTo({ top: 0 }); }} onLogout={logout} />
      : <>
        <PortalHeader />
        <main className="staff-main">
          {state.phase === "loading" && <Loading label="Открываем рабочее место…" />}
          {state.phase === "retry" && <Feedback text={state.error} retry={() => {
            setState({ phase: "loading" });
            setRestoration((value) => value + 1);
          }} />}
          {(state.phase === "login" || switching) && <LoginScreen options={options.data} optionsError={options.error}
            retry={options.retry} onSignIn={signIn} onCancel={switching ? () => setSwitching(false) : undefined} notice={notice} />}
        </main>
      </>}
  </div>;
}
