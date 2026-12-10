"use client";

import { Cloud, Radio, Server, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { api, errorMessage } from "@/lib/api";
import type { LLMMode, LLMSettings } from "@/lib/types";
import { Modal } from "./modal";

const providers = [
  { id: "local_fallback", label: "Локальный ИИ (офлайн)", privacy: "100% локально", icon: ShieldCheck },
  { id: "gemini", label: "Gemini (Google AI Studio)", privacy: "Облако без ПДн", icon: Cloud },
  { id: "ollama", label: "Локальная Ollama (контур ЧГУ)", privacy: "100% локально", icon: Server },
] as const;

export function LlmSettingsDialog({ onClose, onUpdate }: {
  onClose: () => void;
  onUpdate: (settings: LLMSettings) => void;
}) {
  const [settings, setSettings] = useState<LLMSettings>();
  const [provider, setProvider] = useState<LLMMode>("local_fallback");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void api.llmSettings(controller.signal).then((value) => {
      if (controller.signal.aborted) return;
      setSettings(value);
      setProvider(value.configured_provider);
    }, (failure: unknown) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, []);

  async function save() {
    setBusy(true);
    setError("");
    try {
      const updated = await api.updateLlmSettings({
        provider,
        api_key: provider === "gemini" ? key.trim() || undefined : undefined,
      });
      setKey("");
      setSettings(updated);
      onUpdate(updated);
      if (updated.configured_provider === updated.provider) onClose();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title="Провайдер ИИ" onClose={() => { if (!busy) onClose(); }}>
      <form className="modal-form" onSubmit={(event) => {
        event.preventDefault();
        if (!busy && settings) void save();
      }}>
        {!settings && !error && <p role="status">Загружаем настройки…</p>}
        {settings && (
          <>
            <fieldset className="provider-options" disabled={busy}>
              <legend className="sr-only">Режим обработки данных</legend>
              {providers.map(({ id, label, privacy, icon: Icon }) => (
                <label key={id} className="provider-option">
                  <input type="radio" name="provider" value={id} checked={provider === id}
                    onChange={() => { setProvider(id); setKey(""); }} />
                  <Icon size={18} aria-hidden="true" />
                  <span><strong>{label}</strong><small>{privacy}</small></span>
                </label>
              ))}
            </fieldset>
            {provider === "gemini" && (
              <label>
                Ключ Gemini
                <input className="widget-field" type="password" value={key} autoComplete="off" disabled={busy}
                  placeholder={settings.configured_provider === "gemini" && settings.has_api_key
                    ? "Ключ сохранён" : "Введите ключ при необходимости"}
                  onChange={(event) => setKey(event.target.value)} />
              </label>
            )}
            {settings.configured_provider === "gemini" && settings.provider === "local_fallback" && provider === "gemini" && (
              <p role="status">До добавления ключа используется локальный режим.</p>
            )}
          </>
        )}
        {error && <p className="error-bar" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="button" disabled={busy} onClick={onClose}>Закрыть</button>
          <button type="submit" className="button primary" disabled={!settings || busy}>
            <Radio size={15} /> {busy ? "Сохраняем…" : "Применить"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
