import { ArrowRight, ArrowUp, Check, Mail, MapPin, Mic, Paperclip, Plus, ShieldAlert, Sparkles, Square, X } from "lucide-react";
import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import type { AppealPreview, AuthorRole } from "./mobile-api";
import { place } from "./mobile-content";

export interface Draft {
  text: string;
  building: string;
  anonymous: boolean;
  photo: { name: string; url: string } | null;
}

export const emptyDraft: Draft = { text: "", building: "", anonymous: false, photo: null };

type SpeechInput = {
  lang: string;
  interimResults: boolean;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
};

type SpeechWindow = Window & {
  SpeechRecognition?: new () => SpeechInput;
  webkitSpeechRecognition?: new () => SpeechInput;
};

function VoiceButton({ disabled, onTranscript, onVoice, onUnavailable }: {
  disabled: boolean;
  onTranscript: (text: string) => void;
  onVoice: (active: boolean) => void;
  onUnavailable: (msg: string) => void;
}) {
  const recognition = useRef<SpeechInput>(null);
  const [listening, setListening] = useState(false);

  useEffect(() => () => {
    const input = recognition.current;
    if (input) {
      input.onend = input.onerror = input.onresult = null;
      input.abort();
    }
    onVoice(false);
  }, [onVoice]);

  function setActive(active: boolean) {
    setListening(active);
    onVoice(active);
  }

  function toggle() {
    onUnavailable("");
    if (listening) {
      recognition.current?.stop();
      setActive(false);
      return;
    }
    const browser = window as SpeechWindow;
    const Recognition = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
    if (!Recognition) {
      onUnavailable("Голосовой ввод поддерживается в Chrome и Safari.");
      return;
    }

    const input = new Recognition();
    recognition.current = input;
    input.lang = "ru-RU";
    input.interimResults = false;
    input.onresult = ({ results }) => {
      const transcript = Array.from(results, (result) => result[0]?.transcript ?? "").join(" ").trim();
      if (transcript) onTranscript(transcript);
    };
    input.onend = () => {
      recognition.current = null;
      setActive(false);
    };
    input.onerror = () => {
      recognition.current = null;
      setActive(false);
      onUnavailable("Не удалось получить доступ к микрофону.");
    };
    try {
      setActive(true);
      input.start();
    } catch {
      recognition.current = null;
      setActive(false);
      onUnavailable("Не удалось запустить голосовой ввод.");
    }
  }

  return (
    <button
      type="button"
      className={`um-chat-icon-btn ${listening ? "um-chat-icon-active" : ""}`}
      disabled={disabled}
      onClick={toggle}
      aria-pressed={listening}
      aria-label={listening ? "Остановить запись" : "Голосовой ввод"}
      title={listening ? "Остановить запись" : "Голосовой ввод"}
    >
      {listening ? <Square size={16} /> : <Mic size={18} />}
    </button>
  );
}

function AiPreview({ preview, busy, anonymous, matched, onJoin, onSolved }: {
  preview: AppealPreview;
  busy: boolean;
  anonymous: boolean;
  matched: boolean;
  onJoin: (id: number) => void;
  onSolved: () => void;
}) {
  const location = place(preview.room, preview.building);
  const match = preview.matching_incident;
  const hasGuidance = !preview.is_safety_critical && preview.rag_sources.length > 0;
  const guidance = preview.rag_sources.filter((source) => source.source_type !== "past_incident");
  const sources = guidance.length ? guidance : preview.rag_sources;

  return (
    <div className="um-ai" aria-live="polite">
      <div className="um-chips">
        <span className="um-chip">{preview.category}</span>
        {location && <span className="um-chip"><MapPin size={13} /> {location}</span>}
        {preview.recommended_department_name && (
          <span className="um-chip um-chip-teal">→ {preview.recommended_department_name}</span>
        )}
      </div>
      {preview.is_safety_critical && (
        <div className="um-critical" role="alert">
          <ShieldAlert size={20} />
          <span>
            <strong>Срочный сигнал безопасности</strong>
            <small>После отправки уведомление мгновенно уйдёт на почту дежурной службы.</small>
          </span>
        </div>
      )}
      {match && (
        <div className="um-subcard">
          <strong>Мы уже знаем об этой проблеме · {match.appeal_count} обр.</strong>
          <p>{match.title}</p>
          {anonymous
            ? <small>Для анонимной подачи нажмите кнопку отправки.</small>
            : (
              <button type="button" className="um-primary" disabled={busy || matched} onClick={() => onJoin(match.id)}>
                <Plus size={16} /> {matched ? "Ваш сигнал учтён" : "Подтвердить (+1)"}
              </button>
            )}
        </div>
      )}
      {hasGuidance && (
        <div className="um-subcard um-guidance">
          <strong><Sparkles size={16} /> Быстрый ответ из базы знаний ЧГУ</strong>
          {sources.slice(0, 2).map((source) => (
            <div key={source.doc_id} className="um-source">
              {source.source_url?.startsWith("https://")
                ? <a href={source.source_url} target="_blank" rel="noreferrer">{source.title} <ArrowRight size={12} /></a>
                : <b>{source.title}</b>}
              <p>{source.snippet}</p>
            </div>
          ))}
          <button type="button" className="um-secondary" disabled={busy} onClick={onSolved}>
            <Check size={16} /> Помогло, заявка не нужна
          </button>
        </div>
      )}
    </div>
  );
}

export function Composer({
  draft,
  preview,
  analyzing,
  error,
  busy,
  listening,
  joined,
  onDraft,
  onVoice,
  onIntake,
  onJoin,
  onSolved,
}: {
  draft: Draft;
  role: AuthorRole;
  preview?: AppealPreview;
  analyzing: boolean;
  error: string;
  busy: boolean;
  listening: boolean;
  joined: ReadonlySet<number>;
  onDraft: (update: Partial<Draft>) => void;
  onVoice: (active: boolean) => void;
  onIntake: () => void;
  onJoin: (id: number) => void;
  onSolved: () => void;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const [voiceNote, setVoiceNote] = useState("");
  const locked = busy || listening;
  const match = preview?.matching_incident;
  const canSend = !locked && !analyzing && draft.text.trim().length >= 3;

  return (
    <section className="um-page">
      <header className="um-page-head">
        <div>
          <span className="um-kicker"><Sparkles size={15} /> ИИ-помощник ЧГУ</span>
          <h2>Сообщить о проблеме</h2>
        </div>
      </header>
      <p className="um-intro">Напишите или надиктуйте своими словами — ИИ сам определит корпус, срочность и направит в нужную службу.</p>

      <form
        className="um-compose-clean"
        onSubmit={(event) => {
          event.preventDefault();
          if (canSend) onIntake();
        }}
      >
        <div className="um-chatgpt-box">
          {draft.photo && (
            <div className="um-photo um-photo-inline">
              <Image unoptimized src={draft.photo.url} alt="Прикреплённое фото" width={48} height={38} />
              <span title={draft.photo.name}>{draft.photo.name}</span>
              <button
                type="button"
                className="um-square"
                aria-label="Убрать фото"
                disabled={locked}
                onClick={() => onDraft({ photo: null })}
              >
                <X size={14} />
              </button>
            </div>
          )}

          <textarea
            value={draft.text}
            onChange={(event) => onDraft({ text: event.target.value })}
            placeholder="Например: в аудитории 3-21 уже вторую пару не включается проектор…"
            disabled={locked}
            rows={4}
            aria-label="Опишите проблему"
          />

          <div className="um-chatgpt-bar">
            <div className="um-chatgpt-actions">
              <button
                type="button"
                className="um-chat-icon-btn"
                onClick={() => fileInput.current?.click()}
                disabled={locked}
                aria-label="Прикрепить фото"
                title="Прикрепить фото"
              >
                <Paperclip size={18} />
              </button>
              <VoiceButton
                disabled={busy}
                onVoice={onVoice}
                onUnavailable={setVoiceNote}
                onTranscript={(text) => onDraft({ text: [draft.text.trim(), text].filter(Boolean).join(" ") })}
              />
              <input
                ref={fileInput}
                type="file"
                accept="image/*"
                aria-label="Прикрепить фото"
                hidden
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) onDraft({ photo: { name: file.name, url: URL.createObjectURL(file) } });
                  event.target.value = "";
                }}
              />
              {listening && <span className="um-listening-label">Слушаю…</span>}
            </div>

            <button
              type="submit"
              className="um-chat-send"
              disabled={!canSend}
              aria-label="Отправить обращение"
              title="Отправить"
            >
              <ArrowUp size={18} />
            </button>
          </div>
        </div>

        {voiceNote && <p className="um-inline-status">{voiceNote}</p>}
        {analyzing && <p className="um-inline-status" role="status"><Sparkles size={14} /> ИИ определяет службу…</p>}
        {error && <p className="um-error" role="alert">{error}</p>}

        {preview && (
          <AiPreview
            preview={preview}
            busy={locked}
            anonymous={draft.anonymous}
            matched={Boolean(match && joined.has(match.id))}
            onJoin={onJoin}
            onSolved={onSolved}
          />
        )}

        <label className="um-switch">
          <span>
            <strong>Анонимно</strong>
            <small>Скрыть ФИО в конфликтной ситуации</small>
          </span>
          <input
            type="checkbox"
            role="switch"
            checked={draft.anonymous}
            disabled={locked}
            onChange={(event) => onDraft({ anonymous: event.target.checked })}
          />
        </label>

        <p className="um-email-hint">
          <Mail size={14} aria-hidden="true" />
          <span>Уточнения и статус решения придут на вашу почту — держать UComplex открытым не нужно.</span>
        </p>
      </form>
    </section>
  );
}
