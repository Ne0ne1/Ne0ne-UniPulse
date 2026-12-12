"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { openStaffStream, StaffApiError, staffError } from "@/lib/staff-api";
import type { SyncState } from "./department-queue";

interface Resource<T> {
  key: string;
  data?: T;
  error?: string;
}

export function useStaffResource<T>(key: string, revision: number, load: (signal: AbortSignal) => Promise<T>) {
  const [snapshot, setSnapshot] = useState<Resource<T>>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    void load(signal).then((data) => {
      if (!signal.aborted) setSnapshot({ key, data });
    }, (failure: unknown) => {
      if (!signal.aborted) {
        const transient = failure instanceof StaffApiError && (failure.status === 0 || failure.status >= 500);
        setSnapshot((previous) => ({
          key,
          data: transient && previous?.key === key ? previous.data : undefined,
          error: staffError(failure),
        }));
      }
    });
    return () => controller.abort();
  }, [key, revision, load, attempt]);

  return {
    data: snapshot?.key === key ? snapshot.data : undefined,
    error: snapshot?.key === key ? snapshot.error : undefined,
    retry: () => setAttempt((value) => value + 1),
  };
}

export function useStaffUpdates(token: string) {
  const [revision, setRevision] = useState(0);
  const [sync, setSync] = useState<SyncState>("connecting");
  const channel = useRef<BroadcastChannel>(null);
  const refresh = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    let streamLive = false;
    let pending: ReturnType<typeof setTimeout> | undefined;
    function scheduleRefresh() {
      if (pending !== undefined) return;
      pending = setTimeout(() => {
        pending = undefined;
        refresh();
      }, 90);
    }

    const disconnect = typeof EventSource === "undefined" ? undefined : openStaffStream(token, {
      open: () => {
        streamLive = true;
        setSync("live");
        scheduleRefresh();
      },
      error: () => {
        streamLive = false;
        setSync("polling");
      },
      update: scheduleRefresh,
    });
    const timer = setInterval(() => {
      if (!streamLive) {
        setSync("polling");
        refresh();
      }
    }, 5000);

    const broadcasts = typeof BroadcastChannel === "function" ? new BroadcastChannel("unipulse-staff-refresh") : null;
    channel.current = broadcasts;
    if (broadcasts) broadcasts.onmessage = scheduleRefresh;

    function onVisibilityChange() {
      if (document.visibilityState === "visible") scheduleRefresh();
    }

    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("online", scheduleRefresh);
    return () => {
      disconnect?.();
      broadcasts?.close();
      channel.current = null;
      clearTimeout(pending);
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("online", scheduleRefresh);
    };
  }, [refresh, token]);

  function changed() {
    // Tabs with different profiles receive only an invalidation, without case data.
    channel.current?.postMessage("refresh");
    refresh();
  }

  return { revision, sync, refresh, changed };
}

export function useClaimExpiration(expiresAt: string | null | undefined, onExpired: () => void) {
  useEffect(() => {
    const expires = expiresAt ? Date.parse(expiresAt) : NaN;
    if (!Number.isFinite(expires)) return;
    const timer = window.setTimeout(onExpired, Math.max(100, expires - Date.now() + 250));
    return () => window.clearTimeout(timer);
  }, [expiresAt, onExpired]);
}
