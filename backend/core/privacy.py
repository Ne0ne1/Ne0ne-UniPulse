"""Stage 1A: Privacy Shield — PII redaction, safety-critical & conflict-of-interest detection."""

from __future__ import annotations

import re
from typing import Tuple

PHONE_RE = re.compile(
    r"(?<!\d)(?:\+7|8)[\s\-()]*\d{3}[\s\-()]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)"
)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Public names in the ChSU registry can appear alongside a private name.
PUBLIC_NAME_RE = re.compile(
    r"\b(?:а\.\s*(?:а\.\s*)?кадырова|а\.\s*шерипова|льва\s+яшина|субры\s+кишиевой)\b",
    re.IGNORECASE,
)
CAPITALIZED_NAME = r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ]?[а-яё]{2,})*"
CAPITALIZED_PATRONYMIC = (
    r"(?:[А-ЯЁ][а-яё]+(?:ович|евич|ьич|овна|евна|инична|ична|оглы|кызы)|"
    r"[А-ЯЁ][а-яё]+[ -](?:оглы|кызы))"
)
LOWERCASE_NAME = r"[а-яё]{2,}(?:-[а-яё]{2,})*"
LOWERCASE_PATRONYMIC = (
    r"(?:[а-яё]+(?:ович|евич|ьич|инична|оглы|кызы)|"
    r"[а-яё]+[ -](?:оглы|кызы))"
)
UPPER_INITIALS = r"[А-ЯЁ]\.\s*[А-ЯЁ]\."
FIO_PATTERNS = (
    re.compile(rf"\b{CAPITALIZED_NAME}\s+{CAPITALIZED_NAME}\s+{CAPITALIZED_PATRONYMIC}\b"),
    re.compile(rf"\b{LOWERCASE_NAME}\s+{LOWERCASE_NAME}\s+{LOWERCASE_PATRONYMIC}\b"),
    re.compile(rf"\b{UPPER_INITIALS}\s*{CAPITALIZED_NAME}\b"),
    re.compile(rf"\b{CAPITALIZED_NAME}\s+{UPPER_INITIALS}(?!\w)"),
)

ELECTRICAL_OBJECT = (
    r"(?:(?:розетк|электрощит|проводк|выключател|плафон|светильник|кабел)\w*|"
    r"щит(?:ок|к\w*|а|е|ом|у)?|провод(?:а|е|ов|ом|у|ам|ами|ах|ы)?)"
)
ELECTRICAL_SYMPTOM = (
    r"(?:вывалива|болта|искр|оплав|огол[её]н|трещит|почернел|плавит|греется)\w*"
    r"|повреждени\w*\s+корпус\w*|держится\s+плохо|опасно\s+подключать|оградить"
)
WATER = r"(?:залива\w*|капает|теч[её]т|вода|хлещет|протечк\w*)"
BURNING_SMELL = r"(?:воняет|пахнет)\s+(?:[^\W\d_]+\s+){0,3}(?:пал[её]н|гар|горел|пластик|проводк)\w*"
BASIC_HAZARD = (
    rf"(?:дым\w*|задымлен\w*|пожар\w*|искр(?:ит|ят|ы|ение)\w*|огол[её]н\w*|"
    rf"горит\s+\w*?(?:провод|розетк|щит|урн|мусор|кабел)\w*|{BURNING_SMELL}|запах\s+гари|"
    r"удар(?:ило)?\s+током|(?:короткое\s+)?замыкани\w*|утечк\w*\s+газа|пахнет\s+газом|"
    r"травм\w*|эвакуац\w*|угроз\w*\s+жизн\w*|драк\w*|опасно\s+(?:для\s+жизни|подключать))"
)
BURST = (
    r"(?:сорвало\s+кран\w*|кран\w*\s+сорвало|прорвало\s+труб\w*|труб\w*\s+прорвало|"
    r"затопит|хлещет\s+кипяток|кипяток\s+хлещет)"
)
BURST_RE = re.compile(rf"\b{BURST}\b")
NEGATED_HAZARD_RE = re.compile(
    rf"\b(?:не\s+(?:(?:{BASIC_HAZARD}|{ELECTRICAL_SYMPTOM}|{WATER}|{BURST})\b|"
    r"(?:пахнет|воняет|горит)\b)|"
    r"(?:без|нет)\s+(?:запаха\s+гари|искр\w*|дыма|задымления)|"
    r"(?:запаха\s+гари|искр|дыма)\s+нет)\b"
)
SOCKET_HAZARD_RE = re.compile(
    rf"\b{ELECTRICAL_OBJECT}\b[^.!?;]{{0,45}}\b(?:{ELECTRICAL_SYMPTOM})\b|"
    rf"\b(?:{ELECTRICAL_SYMPTOM})\b[^.!?;]{{0,45}}\b{ELECTRICAL_OBJECT}\b"
)
FLOODED_ELECTRICAL_RE = re.compile(
    rf"\b{WATER}\b[^.!?;]{{0,55}}\b{ELECTRICAL_OBJECT}\b|"
    rf"\b{ELECTRICAL_OBJECT}\b[^.!?;]{{0,55}}\b{WATER}\b"
)
BASIC_HAZARD_RE = re.compile(rf"\b{BASIC_HAZARD}\b")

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
TEACHER_CONDUCT_RE = re.compile(
    r"\b(?:преподавател\w*|учител\w*|препод\w*|лектор\w*).{0,45}"
    r"(?:спит|уснул\w*|засыпа\w*|не вед[её]т|хамит|кричит|ор[её]т|унижа\w*|меша\w* учить\w*|не приходит)|"
    r"(?:спит|уснул\w*|засыпа\w*|хамит|кричит|унижа\w*)\w*.{0,45}"
    r"\b(?:преподавател\w*|учител\w*|препод\w*|на паре|на уроке|на заняти\w*)",
    re.IGNORECASE,
)


def _mask_names(text: str) -> str:
    spans = sorted(match.span() for pattern in FIO_PATTERNS for match in pattern.finditer(text))
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    for start, end in reversed(merged):
        text = f"{text[:start]}[ФИО_СКРЫТО]{text[end:]}"
    return text


def redact_pii(text: str) -> Tuple[str, list[str]]:
    """Mask phone numbers, emails, and Russian full names before any external LLM call."""
    detected: list[str] = []
    redacted = text

    if PHONE_RE.search(redacted):
        detected.append("phone")
        redacted = PHONE_RE.sub("[ТЕЛ_СКРЫТО]", redacted)

    if EMAIL_RE.search(redacted):
        detected.append("email")
        redacted = EMAIL_RE.sub("[EMAIL_СКРЫТО]", redacted)

    # Apply the mask between preserved spans so an address never consumes a neighboring name.
    parts: list[str] = []
    start = 0
    for public_name in PUBLIC_NAME_RE.finditer(redacted):
        if re.search(r"\b[а-яё]\.\s*$", redacted[:public_name.start()], re.IGNORECASE):
            continue
        parts.extend((_mask_names(redacted[start:public_name.start()]), public_name[0]))
        start = public_name.end()
    parts.append(_mask_names(redacted[start:]))
    masked = "".join(parts)
    if masked != redacted:
        detected.append("fio")
    return masked, detected


def detect_plumbing_emergency(text: str) -> bool:
    return bool(BURST_RE.search(_positive_hazard_text(text)))


def _positive_hazard_text(text: str) -> str:
    return NEGATED_HAZARD_RE.sub(lambda match: " " * len(match[0]), text.lower())


def detect_safety_critical(text: str) -> bool:
    """Single-appeal safety override: always CRITICAL regardless of cluster size."""
    symptoms = _positive_hazard_text(text)
    return bool(
        BASIC_HAZARD_RE.search(symptoms)
        or SOCKET_HAZARD_RE.search(symptoms)
        or FLOODED_ELECTRICAL_RE.search(symptoms)
        or BURST_RE.search(symptoms)
    )


def detect_sensitive_conflict(text: str, is_anonymous: bool = False) -> bool:
    """Detect complaints against staff/departments to prevent conflict-of-interest auto-routing."""
    low = text.lower()
    if any(kw in low for kw in CONFLICT_KEYWORDS):
        return True
    if TEACHER_CONDUCT_RE.search(low):
        return True
    if is_anonymous and any(w in low for w in ("сотрудник", "преподавател", "учител", "деканат", "кафедр")):
        return True
    return False
