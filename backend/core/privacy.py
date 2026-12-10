"""Stage 1A: Privacy Shield — PII redaction, safety-critical & conflict-of-interest detection."""

from __future__ import annotations

import re
from typing import Tuple

PHONE_RE = re.compile(
    r"(?<!\d)(?:\+7|8)[\s\-()]*\d{3}[\s\-()]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)"
)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Matches "Иванов И.И.", "Иванов П. С." (common Russian surname + initials)
FIO_INITIALS_RE = re.compile(r"\b[А-ЯЁ][а-яё]{2,}\s+[А-ЯЁ]\.\s*[А-ЯЁ]\.")

SAFETY_KEYWORDS = (
    "искрит",
    "искры",
    "запах гари",
    "пахнет гар",
    "пахнет горел",
    "дым",
    "пожар",
    "горит ",
    "оголённ",
    "оголенн",
    "ударило током",
    "удар током",
    "короткое замыкание",
    "замыкание",
    "утечка газа",
    "пахнет газом",
    "травма",
    "эвакуац",
    "угроза жизн",
    "драка",
    "опасно для жизни",
    "провод рядом с водой",
    "провод рядом с раковиной",
)

CONFLICT_KEYWORDS = (
    "жалоба на сотрудника",
    "жалоба на преподавателя",
    "оскорбляет",
    "грубит",
    "вымогает",
    "взятк",
    "предвзято",
    "давление на групп",
    "независимую проверку",
    "боимся отправлять жалобу на кафедру",
    "конфликт интересов",
    "анонимная жалоба",
)


def redact_pii(text: str) -> Tuple[str, list[str]]:
    """Mask phone numbers, emails, and Russian FIO initials before any external LLM call."""
    detected: list[str] = []
    redacted = text

    if PHONE_RE.search(redacted):
        detected.append("phone")
        redacted = PHONE_RE.sub("[ТЕЛ_СКРЫТО]", redacted)

    if EMAIL_RE.search(redacted):
        detected.append("email")
        redacted = EMAIL_RE.sub("[EMAIL_СКРЫТО]", redacted)

    if FIO_INITIALS_RE.search(redacted):
        detected.append("fio")
        redacted = FIO_INITIALS_RE.sub("[ФИО_СКРЫТО]", redacted)

    return redacted, detected


def detect_safety_critical(text: str) -> bool:
    """Single-appeal safety override (Case Q&A #24): always CRITICAL regardless of cluster size."""
    low = text.lower()
    return any(kw in low for kw in SAFETY_KEYWORDS)


def detect_sensitive_conflict(text: str, is_anonymous: bool = False) -> bool:
    """Detect complaints against staff/departments to prevent conflict-of-interest auto-routing."""
    low = text.lower()
    if any(kw in low for kw in CONFLICT_KEYWORDS):
        return True
    if is_anonymous and any(w in low for w in ("сотрудник", "преподавател", "деканат", "кафедр")):
        return True
    return False
