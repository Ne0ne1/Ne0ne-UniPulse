import { ArrowUp, Mic, Paperclip, Square, X } from "lucide-react";
import Image from "next/image";
import { useEffect, useRef, useState } from "react";

export interface Draft {
  text: string;
  anonymous: boolean;
  photo: { name: string; url: string } | null;
}

export const emptyDraft: Draft = { text: "", anonymous: false, photo: null };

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
    recognition.current = null;
    onVoice(false);
  }, [onVoice]);

  function setActive(active: boolean) {
    setListening(active);
    onVoice(active);
  }

  function toggle() {
    onUnavailable("");
    if (recognition.current) {
      recognition.current.stop();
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
      if (recognition.current !== input) return;
      const transcript = Array.from(results, (result) => result[0]?.transcript ?? "").join(" ").trim();
      if (transcript) onTranscript(transcript);
    };
    input.onend = () => {
      if (recognition.current !== input) return;
      recognition.current = null;
      setActive(false);
    };
    input.onerror = () => {
      if (recognition.current !== input) return;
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

export function Composer({
  draft, error, busy, listening, replying, followup, onDraft, onVoice, onIntake,
}: {
  draft: Draft;
  replying?: boolean;
  followup?: boolean;
  error: string;
  busy: boolean;
  listening: boolean;
  onDraft: (update: Partial<Draft>) => void;
  onVoice: (active: boolean) => void;
  onIntake: () => void;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const [voiceNote, setVoiceNote] = useState("");
  const [photoError, setPhotoError] = useState("");
  const locked = busy || listening;
  const canSend = !locked && (draft.text.trim().length > 0 || (!replying && !followup && Boolean(draft.photo)));

  return (
    <section className="um-page" aria-label="Новое обращение">
      {voiceNote && <p className="um-inline-status" role="status">{voiceNote}</p>}
      {photoError && <p className="um-error" role="alert">{photoError}</p>}
      {error && <p className="um-error" role="alert">{error}</p>}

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
            placeholder={followup ? "Задайте уточняющий вопрос…" : replying ? "Ваш ответ…" : "Опишите проблему или задайте вопрос…"}
            disabled={locked}
            rows={followup ? 2 : 4}
            aria-label={followup ? "Уточняющий вопрос" : replying ? "Ответ на уточнение" : "Опишите проблему"}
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
                  event.target.value = "";
                  if (!file) return;
                  if (!file.type.startsWith("image/")) {
                    setPhotoError("Выберите файл изображения.");
                    return;
                  }
                  setPhotoError("");
                  onDraft({ photo: { name: file.name, url: URL.createObjectURL(file) } });
                }}
              />
            </div>

            <button
              type="submit"
              className="um-chat-send"
              disabled={!canSend}
              aria-label={followup ? "Отправить вопрос" : "Отправить обращение"}
              title="Отправить"
            >
              <ArrowUp size={18} />
            </button>
          </div>
        </div>

        <label className="um-switch">
          <strong>Анонимно</strong>
          <input
            type="checkbox"
            role="switch"
            checked={draft.anonymous}
            disabled={locked}
            onChange={(event) => onDraft({ anonymous: event.target.checked })}
          />
        </label>

        <p className="uc-assistant-email">Уточнения и статус решения придут на вашу почту</p>
      </form>
    </section>
  );
}
