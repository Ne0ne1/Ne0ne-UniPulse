"""Stage 3: Unified OpenAI-compatible LLM Gateway (Gemini API / Local Ollama / Deterministic Offline Fallback)."""

from __future__ import annotations

import json
import os
from typing import Any, Optional

from backend.core.schemas import LLMMode


class LLMGatewayConfig:
    """Mutable runtime provider config so the UI can switch Cloud <-> Local without code changes."""

    def __init__(self) -> None:
        self.provider: LLMMode = self._detect_initial_provider()
        self.base_url: str = os.getenv(
            "LLM_BASE_URL",
            "https://generativelanguage.googleapis.com/v1beta/openai/",
        )
        self.api_key: str = os.getenv("LLM_API_KEY") or os.getenv("GEMINI_API_KEY") or ""
        self.model: str = os.getenv("LLM_MODEL", "gemini-2.5-flash")
        self.timeout_sec: float = float(os.getenv("LLM_TIMEOUT_SEC", "12"))

    def _detect_initial_provider(self) -> LLMMode:
        raw = (os.getenv("LLM_PROVIDER") or "").strip().lower()
        api_key = os.getenv("LLM_API_KEY") or os.getenv("GEMINI_API_KEY") or ""
        if raw == "ollama":
            return "ollama"
        if raw in {"gemini", "openai_compat"} and api_key:
            return raw  # type: ignore[return-value]
        if api_key:
            return "gemini"
        return "local_fallback"

    def active_mode(self) -> LLMMode:
        if self.provider == "local_fallback":
            return "local_fallback"
        if self.provider == "ollama":
            return "ollama"
        if not self.api_key:
            return "local_fallback"
        return self.provider

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "provider": self.active_mode(),
            "configured_provider": self.provider,
            "base_url": self.base_url,
            "model": self.model,
            "has_api_key": bool(self.api_key),
            "privacy_mode": "local_only" if self.active_mode() in {"ollama", "local_fallback"} else "pii_redacted_cloud",
        }

    def update(
        self,
        provider: Optional[LLMMode] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> dict[str, Any]:
        if provider is not None:
            self.provider = provider
            if provider == "ollama" and not base_url:
                self.base_url = "http://localhost:11434/v1"
                self.model = model or "qwen2.5:7b"
            elif provider == "gemini" and not base_url:
                self.base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
                self.model = model or "gemini-2.5-flash"
        if base_url is not None:
            self.base_url = base_url
        if model is not None:
            self.model = model
        if api_key is not None:
            self.api_key = api_key
        return self.to_public_dict()


_GATEWAY_CONFIG = LLMGatewayConfig()


def get_gateway_config() -> LLMGatewayConfig:
    return _GATEWAY_CONFIG


def chat_json(
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 350,
) -> Optional[dict[str, Any]]:
    """Send a redacted JSON-only request through the active OpenAI-compatible provider.

    Returns None on local_fallback or any network/provider error so the caller gracefully
    uses deterministic synthesis without ever crashing the demo.
    """
    cfg = get_gateway_config()
    mode = cfg.active_mode()
    if mode == "local_fallback":
        return None

    try:
        from openai import OpenAI

        client = OpenAI(
            api_key=cfg.api_key or "ollama",
            base_url=cfg.base_url,
            timeout=cfg.timeout_sec,
        )
        resp = client.chat.completions.create(
            model=cfg.model,
            temperature=0.1,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        content = (resp.choices[0].message.content or "").strip()
        if content.startswith("```"):
            content = content.strip("`")
            if content.lower().startswith("json"):
                content = content[4:].strip()
        return json.loads(content)
    except Exception:
        return None


def enrich_cluster_with_llm(
    redacted_texts: list[str],
    default_title: str,
    default_summary: str,
    default_action: str,
    department_name: str,
) -> tuple[str, str, str, LLMMode]:
    """Optionally polish incident card wording via active LLM; guaranteed deterministic fallback."""
    cfg = get_gateway_config()
    mode = cfg.active_mode()
    if mode == "local_fallback":
        return default_title, default_summary, default_action, "local_fallback"

    system_prompt = (
        "Ты аналитик системы UniPulse ЧГУ. Отвечай ТОЛЬКО валидным JSON с ключами "
        "title, summary, recommended_action на русском языке. Не выдумывай факты, "
        "формулируй причину как гипотезу, требующую проверки сотрудником."
    )
    joined = "\n".join(f"- {t}" for t in redacted_texts[:8])
    user_prompt = (
        f"Обращения (PII удалены):\n{joined}\n\n"
        f"Рекомендуемое подразделение: {department_name}\n"
        f"Базовый заголовок: {default_title}\n"
        f"Верни краткий точный JSON."
    )
    parsed = chat_json(system_prompt, user_prompt, max_tokens=280)
    if not isinstance(parsed, dict):
        return default_title, default_summary, default_action, "local_fallback"

    title = str(parsed.get("title") or default_title).strip()
    summary = str(parsed.get("summary") or default_summary).strip()
    action = str(parsed.get("recommended_action") or default_action).strip()
    return title, summary, action, mode
