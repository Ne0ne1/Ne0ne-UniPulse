"use client";

import { Download, FileUp, Files, FlaskConical, RotateCcw, Upload, X } from "lucide-react";
import { useRef, useState } from "react";
import type { ImportSource } from "@/lib/api";

function CsvDrop({ label, file, disabled, onChange, optional = false }: {
  label: string;
  optional?: boolean;
  file?: File;
  disabled: boolean;
  onChange: (file?: File) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const fieldLabel = optional ? `${label} (необязательно)` : label;
  const [dragging, setDragging] = useState(false);

  return (
    <div
      className={`file-field ${dragging ? "drag-active" : ""}`}
      onDragOver={(event) => {
        event.preventDefault();
        event.dataTransfer.dropEffect = disabled ? "none" : "copy";
        if (!disabled) setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        if (!disabled && event.dataTransfer.files[0]) onChange(event.dataTransfer.files[0]);
      }}
    >
      <input
        ref={input}
        type="file"
        accept=".csv,text/csv"
        aria-label={fieldLabel}
        hidden
        disabled={disabled}
        onChange={(event) => {
          if (event.currentTarget.files?.[0]) onChange(event.currentTarget.files[0]);
          event.currentTarget.value = "";
        }}
      />
      <button className="file-pick" type="button" disabled={disabled} onClick={() => input.current?.click()} title={file?.name ?? fieldLabel}>
        <FileUp size={16} aria-hidden="true" />
        <span>{file?.name ?? fieldLabel}</span>
      </button>
      {file && <button className="icon-button file-clear" type="button" disabled={disabled} onClick={() => onChange()} aria-label={`Убрать файл ${file.name}`}><X size={15} /></button>}
    </div>
  );
}

export function ImportBar({ busy, feedback, onImport, onReset, onExport }: {
  busy: boolean;
  feedback?: { message: string; error?: boolean } | null;
  onImport: (source: ImportSource) => Promise<boolean>;
  onReset: () => void;
  onExport: (format: "csv" | "json") => void;
}) {
  const [appeals, setAppeals] = useState<File>();
  const [departments, setDepartments] = useState<File>();

  return (
    <div className="data-tools" aria-busy={busy}>
      <section>
        <h3>Демонстрационные наборы</h3>
        <p>Синтетические обращения и справочник подразделений ЧГУ v2.</p>
        <button type="button" className="button primary" disabled={busy} onClick={() => void onImport({ demo: 500 })}><Files size={16} /> Официальный датасет ЧГУ · 500</button>
        <button type="button" className="button demo" disabled={busy} onClick={() => void onImport({ demo: 5 })}><FlaskConical size={16} /> Демо 5 (#001–#005)</button>
      </section>
      <section>
        <h3>Импорт CSV</h3>
        <p>Выберите appeals_v2.csv и при необходимости departments_v2.csv. Прежний формат CSV также поддерживается.</p>
        <CsvDrop label="Обращения CSV" file={appeals} onChange={setAppeals} disabled={busy} />
        <CsvDrop label="Подразделения CSV" optional file={departments} onChange={setDepartments} disabled={busy} />
        <button type="button" className="button" disabled={!appeals || busy} onClick={async () => {
          if (appeals && await onImport({ appeals, departments })) {
            setAppeals(undefined);
            setDepartments(undefined);
          }
        }}><Upload size={15} /> Импорт CSV</button>
      </section>
      <section>
        <h3>Экспорт карточек проблем</h3>
        <div className="data-actions">
          <button type="button" className="button" disabled={busy} onClick={() => onExport("csv")}><Download size={15} /> CSV</button>
          <button type="button" className="button" disabled={busy} onClick={() => onExport("json")}><Download size={15} /> JSON</button>
        </div>
      </section>
      {feedback && <p className={feedback.error ? "error-bar" : "data-feedback"} role={feedback.error ? "alert" : "status"}>{feedback.message}</p>}
      <button type="button" className="button data-reset" disabled={busy} onClick={onReset}><RotateCcw size={15} /> Сбросить стенд</button>
    </div>
  );
}
