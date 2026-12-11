"use client";

import { useEffect, useRef, useState } from "react";
import "@/app/mobile-ucomplex.css";
import type { DisputedAppeal, IncidentDetail } from "@/lib/types";
import { CampusPulse } from "./iphone/campus-pulse";
import { Composer, emptyDraft, type Draft } from "./iphone/composer";
import {
  mobileApi, mobileError, type AppealIntakeResult, type AppealPreview, type AuthorRole,
  type CampusPulseItem, type StudentIncident,
} from "./iphone/mobile-api";
import { moveTrackedAppeal, trackAppeal, updateTrackedAppeals, useTrackedAppeals, type TrackedAppeal } from "./iphone/mobile-session";
import { MyAppeals, type ClarifiedAppeal } from "./iphone/my-appeals";
import { PhoneShell, type MobileTab } from "./iphone/phone-shell";
import { Portal } from "./iphone/portal";

type Props = {
  disputed: DisputedAppeal[] | undefined;
  disputedError: string;
  selfServed: number;
  onSelfServed: () => void;
  onBusyChange: (busy: boolean) => void;
  onRefresh: () => void;
  onOpenIncident: (id: number, detail?: IncidentDetail) => void;
};

type IncidentSnapshot<T> = { id: number; revision: number; data?: T; error?: string };

export function UComplexDemo(props: Props) {
  const { disputed, disputedError, selfServed, onSelfServed, onBusyChange, onRefresh } = props;
  const [tab, setTab] = useState<MobileTab>("portal");
  const [role, setRole] = useState<AuthorRole>("student");
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [previewAttempt, setPreviewAttempt] = useState(0);
  const [listening, setListening] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const mutation = useRef(false);

  const items = useTrackedAppeals();
  const joined = new Set(items.filter((item) => item.joined).map((item) => item.incident_id));
  const [selected, setSelected] = useState<number | null>(null);
  const [clarified, setClarified] = useState<ClarifiedAppeal[]>([]);
  const trackedIds = new Set(items.map((item) => item.appeal_id));
  const visibleDisputes = disputed?.filter((item) => trackedIds.has(item.appeal_id));
  const pending = visibleDisputes?.filter((item) =>
    clarified.find((entry) => entry.item.appeal_id === item.appeal_id)?.result.disputed ?? true,
  );

  const text = draft.text.trim();
  const previewKey = tab === "compose" && text.length >= 3 ? JSON.stringify([text, role, previewAttempt]) : "";
  const [previewResponse, setPreviewResponse] = useState<{ key: string; data?: AppealPreview; error?: string }>();
  const preview = previewKey && previewResponse?.key === previewKey ? previewResponse : undefined;
  const analyzing = Boolean(previewKey && !preview);
  const photoUrl = draft.photo?.url;

  useEffect(() => {
    if (!previewKey) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      mobileApi.preview({ text, author_role: role }, controller.signal).then(
        (data) => { if (!controller.signal.aborted) setPreviewResponse({ key: previewKey, data }); },
        (reason) => { if (!controller.signal.aborted) setPreviewResponse({ key: previewKey, error: mobileError(reason) }); },
      );
    }, 220);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [role, text, previewKey]);

  useEffect(() => () => {
    if (photoUrl?.startsWith("blob:")) URL.revokeObjectURL(photoUrl);
  }, [photoUrl]);

  const [pulseRevision, setPulseRevision] = useState(0);
  const [pulse, setPulse] = useState<{ revision: number; items?: CampusPulseItem[]; error?: string }>();
  const pulseLoading = pulse?.revision !== pulseRevision;

  useEffect(() => {
    const controller = new AbortController();
    mobileApi.pulse(controller.signal).then(
      (data) => { if (!controller.signal.aborted) setPulse({ revision: pulseRevision, items: data }); },
      (reason) => {
        if (!controller.signal.aborted) setPulse((previous) => ({
          revision: pulseRevision, items: previous?.items, error: mobileError(reason),
        }));
      },
    );
    return () => controller.abort();
  }, [pulseRevision]);

  const studentId = tab === "activity" ? items.find((item) => item.appeal_id === selected)?.incident_id : undefined;
  const [detailRevision, setDetailRevision] = useState(0);
  const [student, setStudent] = useState<IncidentSnapshot<StudentIncident>>();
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

  function refreshPulse() {
    setPulseRevision((value) => value + 1);
  }

  function showTab(next: MobileTab) {
    if (mutation.current || next === tab) return;
    setError("");
    if (next === "pulse") refreshPulse();
    if (next === "activity") {
      onRefresh();
      if (items.length) {
        const item = items.find((entry) => entry.appeal_id === selected) ?? items[0];
        setSelected(item.appeal_id);
        setDetailRevision((value) => value + 1);
      }
    }
    setTab(next);
  }

  function fillDraft(nextText: string) {
    setError("");
    setPreviewAttempt((value) => value + 1);
    setDraft({ ...emptyDraft, text: nextText });
    setTab("compose");
  }

  function updateDraft(patch: Partial<Draft>) {
    setDraft((previous) => ({ ...previous, ...patch }));
  }

  async function submit(action: () => Promise<void>) {
    if (mutation.current || listening) return;
    mutation.current = true;
    setBusy(true);
    onBusyChange(true);
    setError("");
    try {
      await action();
      setPreviewResponse(undefined);
      refreshPulse();
      onRefresh();
    } catch (reason) {
      setError(mobileError(reason));
    } finally {
      mutation.current = false;
      setBusy(false);
      onBusyChange(false);
    }
  }

  function record(result: AppealIntakeResult, confirmed: boolean) {
    trackAppeal(result, confirmed);
    setSelected(result.appeal_id);
    setDetailRevision((value) => value + 1);
    setTab("activity");
  }

  function join(id: number, comment?: string) {
    if (joined.has(id)) return;
    void submit(async () => {
      const result = await mobileApi.join(id, role, comment);
      setPulse((previous) => previous?.items ? {
        ...previous,
        items: previous.items.map((item) => item.id === id ? { ...item, appeal_count: item.appeal_count + 1 } : item),
      } : previous);
      if (tab === "compose") setDraft(emptyDraft);
      record(result, true);
    });
  }

  function intake() {
    void submit(async () => {
      const result = await mobileApi.intake({
        text, author_role: role,
        is_anonymous: draft.anonymous, attachment_name: draft.photo?.name,
      });
      setDraft(emptyDraft);
      record(result, false);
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

  return (
    <main className="um-stand um-stand-clean">
      <div className="um-stage">
        <PhoneShell tab={tab} onTab={showTab} busy={analyzing || listening || busy} pending={pending?.length ?? 0}>
          {tab === "portal" && (
            <Portal
              role={role}
              onRole={setRole}
              disabled={busy}
              pendingDispute={pending?.[0]}
              onOpenDispute={() => setTab("activity")}
              onCompose={() => showTab("compose")}
              onPulse={() => showTab("pulse")}
              onFaqCert={() => fillDraft("Как получить справку об обучении и сколько дней её делают?")}
              onDelay={() => fillDraft("Я подал заявку на справку об обучении больше 5 рабочих дней назад, но справка ещё не готова.")}
            />
          )}
          {tab === "pulse" && (
            <>
              {error && <p className="um-error um-page-error" role="alert">{error}</p>}
              <CampusPulse
                items={pulse?.items}
                loading={pulseLoading}
                error={pulse?.error ?? ""}
                busy={busy}
                activeId={undefined}
                joined={joined}
                onRefresh={refreshPulse}
                onFocus={() => {}}
                onJoin={join}
                onCompose={() => showTab("compose")}
              />
            </>
          )}
          {tab === "compose" && (
            <Composer
              draft={draft}
              role={role}
              preview={preview?.data}
              analyzing={analyzing}
              error={error || preview?.error || ""}
              busy={busy}
              listening={listening}
              joined={joined}
              onDraft={updateDraft}
              onVoice={setListening}
              onIntake={intake}
              onJoin={join}
              onSolved={() => {
                onSelfServed();
                setDraft(emptyDraft);
                setSelected(null);
                setTab("activity");
              }}
            />
          )}
          {tab === "activity" && (
            <MyAppeals
              items={items}
              disputed={visibleDisputes}
              clarified={clarified}
              error={error || disputedError}
              busy={busy}
              selfServed={selfServed}
              selected={selected}
              detail={currentStudent?.data}
              statusLoading={studentId !== undefined && currentStudent?.revision !== detailRevision}
              statusError={currentStudent?.error ?? ""}
              onRefresh={refreshActivity}
              onSelect={selectTracked}
              onClarify={clarify}
              onCompose={() => showTab("compose")}
            />
          )}
        </PhoneShell>
      </div>
    </main>
  );
}
