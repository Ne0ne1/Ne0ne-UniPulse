"""Stage 1B: Russian text normalizer, entity extractor (building/room/period), intent & category classifier."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Optional

from backend.core.privacy import detect_safety_critical, detect_sensitive_conflict, redact_pii
from backend.core.schemas import AppealIn, IntentType, NormalizedAppeal

ROOM_PATTERNS = [
    re.compile(
        r"(?:ауд\.?|аудитори[яиейю]|каб\.?|кабинет[аеу]?|компьютерн\w*\s+класс\w*|лаборатори[яиейю]|зал\w*)\s*№?\s*(\d{2,4}[а-яa-z]?)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(\d{3})-?(?:й|я|ей|ой)\b", re.IGNORECASE),
    re.compile(r"\b(\d{3})\s+(?:аудитори|кабинет|ауд|каб)", re.IGNORECASE),
]

BUILDING_ALIASES: list[tuple[str, str]] = [
    ("шерипова", "Главный корпус (Шерипова 32)"),
    ("главн", "Главный корпус (Шерипова 32)"),
    ("имфиит", "ИМФиИТ"),
    ("мединститут", "Медицинский институт"),
    ("медицинск", "Медицинский институт"),
    ("(мед)", "Медицинский институт"),
    ("иэиф", "Институт экономики и финансов"),
    ("экономики и финанс", "Институт экономики и финансов"),
    ("агротех", "Агротехнологический институт (Льва Яшина 31)"),
    ("льва яшина", "Агротехнологический институт (Льва Яшина 31)"),
    ("биолого-химич", "Биолого-химический корпус"),
    ("филологич", "Филологический факультет"),
    ("юридическ", "Юридический факультет"),
    ("точка кипения", "Точка кипения – Грозный"),
    ("точки кипения", "Точка кипения – Грозный"),
    ("общежитие №2", "Общежитие №2"),
    ("общежитии №2", "Общежитие №2"),
    ("общежитии номер 2", "Общежитие №2"),
    ("второго общежития", "Общежитие №2"),
    ("втором общежитии", "Общежитие №2"),
    ("общаге 2", "Общежитие №2"),
    ("общежитие №1", "Общежитие №1"),
    ("общежитии №1", "Общежитие №1"),
]

CLASS_PERIOD_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"(?:1-?й|перв\w+)\s+пар", re.IGNORECASE), 1),
    (re.compile(r"(?:2-?й|втор\w+)\s+пар", re.IGNORECASE), 2),
    (re.compile(r"(?:3-?й|треть\w+)\s+пар", re.IGNORECASE), 3),
    (re.compile(r"(?:4-?й|четвёрт\w+|четверт\w+)\s+пар", re.IGNORECASE), 4),
    (re.compile(r"(?:5-?й|пят\w+)\s+пар", re.IGNORECASE), 5),
]

SERVICE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("wifi_net", ("интернет", "вайфай", "wi-fi", "wifi", "нет сети", "пропала сеть", "отвалилась сеть", "подключения к сети", "ничего не грузится")),
    ("ucomplex_auth", ("пароль", "логин", "авторизац", "заблокировали учётк", "заблокировали учетк", "не могу войти", "не пускает в ucomplex", "ошибка входа")),
    ("ucomplex_web", ("ucomplex", "юкомплекс", "личный кабинет", "портал")),
    ("projector", ("проектор", "hdmi", "слайд")),
    ("pc_hw", ("компьютер", "монитор", "клавиатур", "мыш")),
    ("printer", ("принтер", "печатает")),
    ("audio", ("микрофон", "колонк", "звук")),
    ("certificate", ("справк", "выписк", "военкомат")),
    ("schedule", ("расписани", "накладк", "пересдач", "ведомост", "две группы", "две пары")),
    ("heating", ("отоплени", "батаре", "холодно", "ледян")),
    ("hot_water", ("горячей воды", "горячую воду", "горячая вода")),
    ("lighting", ("освещени", "ламп", "не горит свет", "темно")),
    ("elevator", ("лифт",)),
    ("furniture", ("стул", "парт", "окно", "ручка", "двер", "замок", "доск", "маркер", "душно")),
    ("plumbing", ("кран", "протечк", "сануз", "туалет", "раковин")),
    ("stipend", ("стипенди", "стипух", "выплат", "бухгалтери", "матпомощ")),
    ("student_card", ("студенческий билет", "студбилет")),
    ("coworking", ("коворкинг", "точка кипения", "точки кипения", "переговорн")),
    ("science", ("конференци", "грант", "научн", "олимпиад", "кружок")),
    ("canteen", ("столов", "касс", "кулер")),
]

FAQ_MARKERS = (
    "подскажите",
    "как получить",
    "как заказать",
    "где получить",
    "где оформить",
    "как оформить",
    "как подать",
    "как восстановить",
    "где посмотреть",
    "сколько дней",
    "когда начинается",
    "уточнить график",
    "можно ли подключить",
)

DELAY_MARKERS = (
    "срок прошёл",
    "срок прошел",
    "срок истёк",
    "срок истек",
    "не готов",
    "не готова",
    "не подписан",
    "задержк",
    "задержива",
    "уже неделю",
    "больше недели",
    "до сих пор не",
    "не пришла",
    "не поступила",
    "не зачислена",
    "пятый день",
    "рабочий день",
    "7-й день",
    "6-й",
    "второй день",
)

SUGGESTION_MARKERS = (
    "предлагаю",
    "было бы здорово",
    "идея:",
    "просит выделить",
    "просим открыть",
)


def parse_timestamp_minutes(ts: str) -> Optional[int]:
    """Convert timestamp string to minutes since epoch (or minutes since midnight if HH:MM only)."""
    s = (ts or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%d.%m.%Y %H:%M"):
        try:
            dt = datetime.strptime(s, fmt)
            return int(dt.timestamp() // 60)
        except ValueError:
            continue
    m = re.match(r"^(\d{1,2}):(\d{2})$", s)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    return None


def extract_room(text: str, explicit_room: Optional[str]) -> Optional[str]:
    if explicit_room and explicit_room.strip():
        val = explicit_room.strip()
        m = re.search(r"(\d{2,4}[а-яa-z]?)", val, re.IGNORECASE)
        return m.group(1).lower() if m else val.lower()
    for pat in ROOM_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(1).lower()
    low = text.lower()
    if "лифт" in low:
        return "лифт"
    if "коридор" in low and ("3 этаж" in low or "третьего этажа" in low):
        return "коридор 3 этаж"
    return None


def normalize_building(text: str, explicit_building: Optional[str]) -> Optional[str]:
    combined = f"{explicit_building or ''} {text}".lower()
    for needle, canonical in BUILDING_ALIASES:
        if needle in combined:
            return canonical
    if explicit_building and explicit_building.strip():
        return explicit_building.strip()
    return None


def extract_class_period(text: str) -> Optional[int]:
    for pat, period in CLASS_PERIOD_PATTERNS:
        if pat.search(text):
            return period
    return None


def extract_service_tags(text: str) -> list[str]:
    low = text.lower()
    tags: list[str] = []
    for tag, keywords in SERVICE_RULES:
        if any(kw in low for kw in keywords):
            tags.append(tag)
    return tags


def classify_intent(text: str, is_safety: bool, is_conflict: bool) -> IntentType:
    if is_safety or is_conflict:
        return "incident"
    low = text.lower()
    if any(m in low for m in DELAY_MARKERS):
        return "process_delay"
    if any(m in low for m in SUGGESTION_MARKERS):
        return "suggestion"
    if any(m in low for m in FAQ_MARKERS):
        return "faq"
    return "incident"


def classify_category(
    service_tags: list[str],
    intent_type: IntentType,
    is_safety: bool,
    is_conflict: bool,
) -> str:
    if is_safety:
        return "Безопасность"
    if is_conflict:
        return "Конфликт интересов"
    tag_set = set(service_tags)
    if tag_set & {"wifi_net", "ucomplex_auth", "ucomplex_web"}:
        return "ИТ"
    if tag_set & {"projector", "pc_hw", "printer", "audio"}:
        return "Оборудование"
    if "certificate" in tag_set:
        return "Документооборот"
    if "schedule" in tag_set:
        return "Образовательный процесс"
    if tag_set & {"stipend", "student_card"}:
        return "Студенческие услуги"
    if tag_set & {"heating", "hot_water", "lighting", "elevator", "furniture", "plumbing"}:
        return "Инфраструктура"
    if "science" in tag_set:
        return "Научная деятельность"
    if intent_type == "suggestion" or tag_set & {"coworking", "canteen"}:
        return "Предложения"
    return "Прочее"


def compute_dedup_key(appeal: AppealIn, room: Optional[str], building: Optional[str]) -> str:
    ext = (appeal.external_id or "").strip()
    if ext:
        return ext
    norm_text = re.sub(r"\s+", " ", (appeal.text or "").strip().lower())
    raw = f"{norm_text}|{(appeal.timestamp or '').strip()}|{building or ''}|{room or ''}"
    return "hash_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def normalize_appeal(appeal: AppealIn) -> NormalizedAppeal:
    redacted_text, pii_detected = redact_pii(appeal.text)
    is_safety = detect_safety_critical(appeal.text)
    is_conflict = detect_sensitive_conflict(appeal.text, appeal.is_anonymous)
    room = extract_room(appeal.text, appeal.room)
    building = normalize_building(appeal.text, appeal.building)
    class_period = extract_class_period(appeal.text)
    service_tags = extract_service_tags(appeal.text)
    intent_type = classify_intent(appeal.text, is_safety, is_conflict)
    category = classify_category(service_tags, intent_type, is_safety, is_conflict)
    dedup_key = compute_dedup_key(appeal, room, building)

    missing_fields: list[str] = []
    if not building:
        missing_fields.append("building")
    if not room and category in {"ИТ", "Оборудование", "Инфраструктура", "Безопасность"}:
        missing_fields.append("room")

    return NormalizedAppeal(
        external_id=appeal.external_id or dedup_key,
        dedup_key=dedup_key,
        timestamp=appeal.timestamp,
        timestamp_minutes=parse_timestamp_minutes(appeal.timestamp),
        raw_text=appeal.text,
        redacted_text=redacted_text,
        pii_detected=pii_detected,
        building=building,
        room=room,
        class_period=class_period,
        category=category,
        intent_type=intent_type,
        service_tags=service_tags,
        is_safety_critical=is_safety,
        is_sensitive_conflict=is_conflict,
        missing_fields=missing_fields,
    )
