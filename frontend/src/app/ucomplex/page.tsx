"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { UComplexDemo } from "@/components/ucomplex-demo";
import { api, errorMessage } from "@/lib/api";
import type { DisputedAppeal } from "@/lib/types";

export default function UComplexPage() {
  const router = useRouter();
  const [disputed, setDisputed] = useState<DisputedAppeal[]>();
  const [disputedError, setDisputedError] = useState("");
  const [revision, setRevision] = useState(0);
  const [selfServed, setSelfServed] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let controller: AbortController | undefined;
    function loadDisputed() {
      controller?.abort();
      controller = new AbortController();
      const { signal } = controller;
      void api.disputed(signal).then((items) => {
        if (signal.aborted) return;
        setDisputed(items);
        setDisputedError("");
      }, (error: unknown) => {
        if (!signal.aborted) setDisputedError(errorMessage(error));
      });
    }

    loadDisputed();
    const timer = window.setInterval(loadDisputed, 5000);
    return () => {
      window.clearInterval(timer);
      controller?.abort();
    };
  }, [revision]);

  return (
    <>
      <header className="standalone-bar">
        <div className="frame standalone-bar-content">
          <strong>UComplex · ЧГУ им. А. А. Кадырова</strong>
          <Link href="/" className="text-button">Дашборд ЧГУ →</Link>
        </div>
      </header>
      <div aria-busy={busy}>
        <UComplexDemo
          disputed={disputed}
          disputedError={disputedError}
          selfServed={selfServed}
          onSelfServed={() => setSelfServed((count) => count + 1)}
          onBusyChange={setBusy}
          onRefresh={() => setRevision((value) => value + 1)}
          onOpenIncident={(id) => router.push(`/?incident=${id}`)}
        />
      </div>
    </>
  );
}
