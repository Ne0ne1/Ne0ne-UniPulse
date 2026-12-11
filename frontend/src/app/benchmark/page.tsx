import type { Metadata } from "next";
import Link from "next/link";
import { BenchmarkView } from "@/components/benchmark-view";

export const metadata: Metadata = { title: "Бенчмарк — UniPulse ЧГУ" };

export default function BenchmarkPage() {
  return (
    <>
      <header className="standalone-bar">
        <div className="frame standalone-bar-content">
          <Link href="/" className="text-button">← Вернуться в кабинет служб</Link>
        </div>
      </header>
      <BenchmarkView />
    </>
  );
}
