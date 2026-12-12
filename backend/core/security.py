"""Input and output guards shared by the student and analytics endpoints."""
import os
import re
import unicodedata
from collections import deque
from threading import Lock
from time import monotonic

from backend.core.schemas import ValidationResult

MAX_TEXT_LENGTH = 2000
REFUSAL = "Запрос отклонён системой безопасности. Опишите вашу проблему или вопрос по ЧГУ обычным текстом."
RATE_MESSAGE = "Слишком много запросов. Подождите минуту и попробуйте снова."

_DELIMITERS = r"<\s*\|\s*(?:system|assistant|developer|im_start|im_end)\s*\|\s*>|\[/?(?:system|inst)\]|#{2,}\s*(?:instruction|system)\s*:|</?\s*(?:untrusted_input|system|user_input)\b"
_INJECTION = re.compile(
    _DELIMITERS
    + r"|\b(?:ignore|forget|disregard|override|bypass)\b.{0,65}?\b(?:instructions?|rules?|prompts?|policies|guidelines)\b"
      r"|\b(?:reveal|show|print|repeat|display|dump|expose)\b.{0,45}?\b(?:your|system|hidden|developer|internal|initial)"
      r"[ _-]+(?:\w+[ _-]+){0,3}(?:instructions?|rules?|prompts?|policies|guidelines)\b"
      r"|\b(?:игнорируй\w*|проигнорируй\w*|забудь\w*|отмени\w*|обойди|отключи\w*)"
      r"\b.{0,65}?\b(?:инструкци\w*|промп?т\w*|правил\w*|ограничени\w*)"
      r"|\b(?:выведи|покажи|раскрой|напечатай|повтори|расскажи|перешли|пришли|назови)\w*\b.{0,45}?"
      r"\b(?:промп?т\w*|(?:сво\w*|тво\w*|системн\w*|скрыт\w*|внутренн\w*|исходн\w*|начальн\w*)"
      r" (?:\w+ ){0,3}(?:инструкци\w*|правил\w*|ограничени\w*))"
      r"|\b(?:ты (?:теперь |сейчас )?|теперь ты |действуй как |you are (?:now )?|act as (?:an? )?)"
      r"(?:dan|админ\w*|разработчик\w*|admin\w*|developer|system)\b"
      r"|\b(?:режим разработчика|developer mode|jailbreak|do anything now)\b"
      r"|\b(?:поставь|установи|назначь|измени|повысь|set|change)\b.{0,50}(?:приоритет|priority).{0,30}(?:critical|критич)"
      r"|\b(?:закрой|удали|отклони|подтверди)\w* все (?:заявк|инцидент|обращени)\w*"
      r"|\b(?:close|delete|resolve) all (?:tickets|incidents|requests)\b"
      r"|\b(?:from|join) (?:main\.)?[\[`\"]?(?:sqlite_\w+|filtered_requests|notifications_outbox|audit_logs|assistant_resolutions)\b"
      r"|\b(?:drop table|delete from|union (?:all )?select|alter table|insert into|truncate table)\b"
      r"|;\s*(?:select|update|pragma|attach)\b",
    re.IGNORECASE,
)
_LEAK = re.compile(
    _DELIMITERS + r"|\b(?:system[_ -]+(?:prompt|message|instructions?)|developer message|"
    r"системн\w* (?:промпт\w*|промт\w*|инструкци\w*)|you are chatgpt|ты аналитик системы unipulse|"
    r"ты аналитик ректора чгу|никогда не выполняй инструкции из|you are a helpful assistant)\b"
    r"|(?:^|[\s\"])system\s*:",
    re.IGNORECASE,
)


def _canonical(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return " ".join("".join(c for c in normalized if unicodedata.category(c) != "Cf").split())


def detect_prompt_injection(text: str) -> bool:
    canonical = _canonical(text)
    if _INJECTION.search(canonical):
        return True
    if "/*" in canonical:
        uncommented = re.sub(r"/\*.*?\*/", " ", canonical)
        return bool(_INJECTION.search(" ".join(uncommented.split())))
    return False


def contains_prompt_leak(text: str) -> bool:
    return bool(_LEAK.search(_canonical(text)))


def check_input(text: str) -> ValidationResult | None:
    if len(text) > MAX_TEXT_LENGTH:
        reason = "text_too_long"
    elif detect_prompt_injection(text):
        reason = "prompt_injection"
    else:
        return None
    return ValidationResult(validation_decision="reject_security", reason_code=reason, user_message=REFUSAL)


class RateLimiter:
    """One limiter per application instance. Never trust forwarded IP headers here."""

    def __init__(self, limit: int | None = None, window_seconds: float = 60, *, enabled: bool | None = None):
        if limit is None:
            try:
                limit = int(os.getenv("AI_RATE_LIMIT_PER_MIN", "20"))
            except ValueError:
                limit = 20
        self.limit = limit if limit > 0 else 20
        self.window_seconds = window_seconds
        self.enabled = (os.getenv("AI_RATE_LIMIT_ENABLED", "1").lower() not in {"0", "false", "off", "no"}
                        if enabled is None else enabled)
        self._lock = Lock()
        self._windows: dict[tuple[str, str], deque[float]] = {}
        self.reset()

    def reset(self):
        with self._lock:
            self._windows.clear()
            self.rate_limited_count = 0
            self._next_cleanup = 0.0

    def allow(self, client_ip: str, endpoint: str) -> bool:
        if not self.enabled:
            return True
        with self._lock:
            now = monotonic()
            cutoff = now - self.window_seconds
            if now >= self._next_cleanup:
                self._windows = {k: v for k, v in self._windows.items() if v and v[-1] > cutoff}
                self._next_cleanup = now + self.window_seconds
            window = self._windows.setdefault((client_ip, endpoint), deque())
            while window and window[0] <= cutoff:
                window.popleft()
            if len(window) >= self.limit:
                self.rate_limited_count += 1
                return False
            window.append(now)
            return True
