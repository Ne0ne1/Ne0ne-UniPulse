"use client";

import { Mic, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";

type Recognition = {
  lang: string;
  interimResults: boolean;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
};

type SpeechWindow = Window & {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition;
};

export function appendSpeech(current: string, transcript: string, limit: number) {
  return [current.trimEnd(), transcript].filter(Boolean).join(" ").slice(0, limit);
}

export function VoiceInput({ label, onTranscript, disabled = false }: {
  label: string;
  onTranscript: (value: string) => void;
  disabled?: boolean;
}) {
  const recognition = useRef<Recognition>(null);
  const [listening, setListening] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => () => {
    const input = recognition.current;
    if (input) {
      recognition.current = null;
      input.onend = input.onerror = input.onresult = null;
      input.abort();
    }
  }, []);

  function toggle() {
    setMessage("");
    if (recognition.current) {
      recognition.current.stop();
      return;
    }
    const browser = window as SpeechWindow;
    const SpeechRecognition = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setMessage("В этом браузере можно ввести текст вручную.");
      return;
    }
    const input = new SpeechRecognition();
    recognition.current = input;
    input.lang = "ru-RU";
    input.interimResults = false;
    input.onresult = ({ results }) => {
      if (recognition.current !== input) return;
      const transcript = Array.from(results, (result) => result[0]?.transcript ?? "").join(" ").trim();
      if (transcript) onTranscript(transcript);
    };
    const finish = () => {
      if (recognition.current !== input) return;
      recognition.current = null;
      setListening(false);
    };
    input.onend = finish;
    input.onerror = ({ error }) => {
      finish();
      if (error !== "aborted") {
        setMessage(error === "not-allowed" ? "Разрешите доступ к микрофону или введите текст." : "Речь не распознана. Повторите или введите текст.");
      }
    };
    try {
      input.start();
      setListening(true);
    } catch {
      finish();
      setMessage("Не удалось запустить микрофон. Можно ввести текст.");
    }
  }

  return <span className="staff-voice-control">
    <button className="staff-voice-button" type="button" onClick={toggle} disabled={disabled && !listening}
      aria-label={listening ? "Остановить голосовой ввод" : label} aria-pressed={listening}
      title={listening ? "Остановить голосовой ввод" : label}>
      {listening ? <Square size={18} aria-hidden="true" /> : <Mic size={19} aria-hidden="true" />}
    </button>
    {message && <span className="staff-voice-message" role="status">{message}</span>}
  </span>;
}

export function AiWorking({ label = "ИИ анализирует · qwen2.5:7b" }: { label?: string }) {
  return <p className="staff-ai-working" role="status"><span aria-hidden="true" />{label}</p>;
}
