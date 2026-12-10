"use client";

import { Send } from "lucide-react";
import { useState } from "react";

const replies = [
  "Остальные сайты открывались, не работал только UComplex",
  "Другие сайты тоже не открывались, интернета не было",
];

export function ClarificationForm({ label, busy, onSubmit }: {
  label: string;
  busy: boolean;
  onSubmit: (text: string) => Promise<boolean>;
}) {
  const [text, setText] = useState("");

  return (
    <form className="clarification-form" onSubmit={async (event) => {
      event.preventDefault();
      if (!busy && text.trim().length >= 2 && await onSubmit(text.trim())) setText("");
    }}>
      <label>
        <strong>{label}</strong>
        <input className="widget-field" value={text} placeholder="Введите ответ" required
          disabled={busy} onChange={(event) => setText(event.target.value)} />
      </label>
      <div className="widget-controls">
        {replies.map((reply) => (
          <button key={reply} type="button" className="filter-chip" disabled={busy}
            onClick={() => setText(reply)}>{reply}</button>
        ))}
      </div>
      <button type="submit" className="button primary" disabled={busy || text.trim().length < 2}>
        <Send size={15} /> Отправить уточнение
      </button>
    </form>
  );
}
