"use client";

import { RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { api, errorMessage } from "@/lib/api";
import { modeLabels } from "@/lib/labels";
import type { BenchmarkResult } from "@/lib/types";

const decimal = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const rate = new Intl.NumberFormat("ru-RU", { style: "percent", maximumFractionDigits: 1 });
const rates = [
  ["pairwise_f1", "Pairwise F1"],
  ["pairwise_precision", "Precision"],
  ["pairwise_recall", "Recall"],
  ["routing_accuracy", "Точность маршрутизации"],
  ["safety_recall", "Safety Recall"],
] as const;

export function BenchmarkView() {
  const [run, setRun] = useState(0);
  const [response, setResponse] = useState<{ run: number; result?: BenchmarkResult; error?: string }>();
  const current = response?.run === run ? response : undefined;
  const result = current?.result;

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void api.benchmark(signal).then((result) => {
      if (!signal.aborted) setResponse({ run, result });
    }, (failure: unknown) => {
      if (!signal.aborted) setResponse({ run, error: errorMessage(failure) });
    });
    return () => controller.abort();
  }, [run]);

  return (
    <main className="frame main-content analytics-page">
      <div className="workspace-title">
        <div>
          <h1>Бенчмарк</h1>
          {result && <p>{result.dataset_size === 500
            ? "Официальный эталонный набор · 500 синтетических обращений ЧГУ v2 (D01–D14)"
            : `${result.dataset_size} обращений в контрольной выборке`} · {modeLabels[result.llm_mode]}</p>}
        </div>
        <button type="button" className="button" disabled={!current} onClick={() => setRun(run + 1)}>
          <RefreshCw size={16} /> Перезапустить проверку
        </button>
      </div>
      {!current && <p role="status">Проверяем контрольную выборку…</p>}
      {current?.error && <p className="error-bar" role="alert">{current.error}</p>}
      {result && (
        <>
          <dl className="analytics-metrics benchmark-metrics">
            {rates.map(([key, label]) => (
              <div className="metric analytics-metric" key={key}><dt>{label}</dt><dd>{rate.format(result[key])}</dd></div>
            ))}
            <div className="metric analytics-metric">
              <dt>Экономия времени</dt><dd>{rate.format(result.time_saved_percent / 100)}</dd>
              <p>Оценка {decimal.format(result.estimated_manual_minutes)} мин вручную → {decimal.format(result.estimated_assisted_minutes)} мин с ИИ</p>
              <p>Обработка {decimal.format(result.processing_seconds)} с</p>
            </div>
            <div className="metric analytics-metric"><dt>False Merges</dt><dd>{result.false_merges}</dd></div>
            <div className="metric analytics-metric"><dt>Missed Links</dt><dd>{result.missed_links}</dd></div>
          </dl>
          <section className="panel analytics-panel">
            <h2>Сложные контрольные кейсы</h2>
            <div className="analytics-table-scroll">
              <table className="analytics-table">
                <thead><tr><th scope="col">Кейс</th><th scope="col">Результат</th></tr></thead>
                <tbody>
                  {result.hard_cases_summary.map(({ case: label, passed }) => (
                    <tr key={label}>
                      <td>{label}</td>
                      <td><span className={passed ? "case-pass" : "case-fail"}>{passed ? "Пройден" : "Не пройден"}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </main>
  );
}
