"use client";

import { Download, FileUp, FlaskConical, Mail, RotateCcw, Upload, X } from "lucide-react";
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
        <span>{file?.name ?? label}</span>
      </button>
      {file && <button className="icon-button file-clear" type="button" disabled={disabled} onClick={() => onChange()} aria-label={`Убрать файл ${file.name}`}><X size={15} /></button>}
    </div>
  );
}

export function ImportBar({ busy, onImport, onReset, onExport, emailCount, onOutbox }: {
  busy: boolean;
  onImport: (source: ImportSource) => Promise<boolean>;
  onReset: () => void;
  onExport: (format: "csv" | "json") => void;
  emailCount: number | undefined;
  onOutbox: () => void;
}) {
  const [appeals, setAppeals] = useState<File>();
  const [departments, setDepartments] = useState<File>();

  return (
    <section className="toolbar rounded-2xl border bg-white" aria-label="Инструменты рабочего места">
      <div className="toolbar-group toolbar-files">
        <CsvDrop label="Обращения CSV" file={appeals} onChange={setAppeals} disabled={busy} />
        <CsvDrop label="Подразделения CSV" optional file={departments} onChange={setDepartments} disabled={busy} />
        <button type="button" className="button primary" disabled={!appeals || busy} onClick={async () => {
          if (appeals && await onImport({ appeals, departments })) {
            setAppeals(undefined);
            setDepartments(undefined);
          }
        }}><Upload size={15} /> Импорт CSV</button>
      </div>
      <div className="toolbar-group toolbar-demo">
        <button type="button" className="button demo" disabled={busy} onClick={() => void onImport({ demo: 5 })}><FlaskConical size={16} /> Демо 5 (#001–#005)</button>
        <button type="button" className="button" disabled={busy} onClick={() => void onImport({ demo: 350 })}>Демо 350</button>
        <button type="button" className="button" disabled={busy} onClick={onReset}><RotateCcw size={15} /> Сбросить стенд</button>
      </div>
      <div className="toolbar-group toolbar-export">
        <button type="button" className="button" disabled={busy} onClick={() => onExport("csv")}><Download size={15} /> Экспорт CSV</button>
        <button type="button" className="button" disabled={busy} onClick={() => onExport("json")}>Экспорт JSON</button>
        <button type="button" className="button" onClick={onOutbox}>
          <Mail size={16} /> Журнал Email <span className="queue-count">{emailCount ?? "—"}</span>
        </button>
      </div>
    </section>
  );
}
