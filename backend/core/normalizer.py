"""Stage 1B: Russian text normalizer, entity extractor (ChSU 7 buildings, hyphenated rooms, floor, period), intent & topic classifier."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Optional

from backend.core.campus import (
    LEGACY_BUILDING_ALIASES,
    OFFICIAL_CHSU_BUILDINGS,
    TOPIC_REGISTRY,
    resolve_chsu_building,
)
from backend.core.privacy import detect_safety_critical, detect_sensitive_conflict, redact_pii
from backend.core.schemas import AppealIn, IntentType, NormalizedAppeal

# Keep BUILDING_ALIASES exported for backward compatibility with sql_agent / tests
BUILDING_ALIASES: list[tuple[str, str]] = [
    (b.lower(), b) for b in OFFICIAL_CHSU_BUILDINGS
] + LEGACY_BUILDING_ALIASES

# 1. Hyphenated rooms like 2-05, 3-21, 3-21-й, 2-17, 3-29, 3-42, 2-01
HYPHEN_ROOM_TEXT_RE = re.compile(
    r"(?<![\d–—-])([1-9]\d?[-–—]\d{2}[а-яёa-z]??)(?:-?(?:й|я|ей|ой))?(?!\w|[-–—]\d)",
    re.IGNORECASE,
)

# 2. Classic 3-digit / contextual room patterns (305, 210, 214, 118, 205, 303, "в 210", "ауд. 305")
ROOM_PATTERNS = [
    re.compile(
        r"(?:ауд\.?|аудитори[яиейю]|каб\.?|кабинет[аеу]?|компьютерн\w*\s+класс\w*|лаборатори[яиейю]|зал\w*)\s*№?\s*([1-9]\d?[-–—]\d{2}[а-яa-z]?|\d{3,4}[а-яa-z]?)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(\d{3})-?(?:й|я|ей|ой)\b", re.IGNORECASE),
    re.compile(r"\b(\d{3})\s+(?:аудитори|кабинет|ауд|каб|второго|первого)", re.IGNORECASE),
    re.compile(
        r"(?:\bв|\bиз|\bу|\bоколо|\bвозле|\bдля|\bна\s+компьютерах|\bна\s+пк\s+в|\bряд\w*\s+в?)\s+(\d{3})\b(?!\s*(?:числ|ноябр|декабр|год|руб|дн|мин|чел))",
        re.IGNORECASE,
    ),
]

FLOOR_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"\b(?:1-?(?:м|го|й)?|перв\w+)\s+этаж", re.IGNORECASE), 1),
    (re.compile(r"\b(?:2-?(?:м|го|й)?|втор\w+)\s+этаж", re.IGNORECASE), 2),
    (re.compile(r"\b(?:3-?(?:м|го|й)?|трет\w+)\s+этаж", re.IGNORECASE), 3),
    (re.compile(r"\b(?:4-?(?:м|го|й)?|четв[её]рт\w+)\s+этаж", re.IGNORECASE), 4),
]

CLASS_PERIOD_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"(?:1-?й|перв\w+)\s+пар", re.IGNORECASE), 1),
    (re.compile(r"(?:2-?й|втор\w+)\s+пар", re.IGNORECASE), 2),
    (re.compile(r"(?:3-?й|треть\w+)\s+пар", re.IGNORECASE), 3),
    (re.compile(r"(?:4-?й|четвёрт\w+|четверт\w+)\s+пар", re.IGNORECASE), 4),
    (re.compile(r"(?:5-?й|пят\w+)\s+пар", re.IGNORECASE), 5),
]

# Polite boilerplate prefixes & suffixes in v2 that MUST NOT flip real incidents into FAQ
POLITE_PREFIX_RE = re.compile(
    r"^\s*(?:здра(?:в)?ствуйте|добрый\s+день|доброе\s+утро|приветствую|подскажите,?\s*пожалуй?ста)\s*[,:.!\-]?\s*",
    re.IGNORECASE,
)
POLITE_SUFFIX_RE = re.compile(
    r"(?:[.?!]\s*|\s+)(?:(?:подскажите,?\s*)?(?:куда\s+обратиться|к\s+кому\s+идти|кому\s+жаловаться)|к\s+кому\s+можно\s+обратиться|"
    r"проверьте,?\s*пожалуй?ста|можно\s+проверить|можно\s+уточнить|нужна\s+помощь|"
    r"проблема\s+пока\s+сохраняется|у\s+других\s+тоже\s+так)\s*[.?!]*\s*",
    re.IGNORECASE,
)

DELAY_MARKERS = (
    "срок прошёл",
    "срок прошел",
    "срок истёк",
    "срок истек",
    "прошло больше пяти рабочих дней",
    "пять рабочих дней",
    "уже конец следующей недели",
    "до сих пор не получил",
    "до сих пор не",
    "никто еще не забрал",
    "никто ещё не забрал",
    "еще не готова",
    "ещё не готова",
    "не готова",
    "документ еще не готов",
    "не готов",
    "не подписан",
    "задержк",
    "задержива",
    "уже неделю",
    "больше недели",
    "еще не пришла стипендия",
    "стипендия не пришла",
    "не пришла",
    "не поступило",
    "не поступили",
    "не поступила",
    "нет поступления",
    "не вижу поступления",
    "перечисляли ли уже стипендию",
    "когда будет перечисление стипендии",
    "сроки перечисления стипендии",
    "обещали выдать сегодня",
    "не зачислена",
    "пятый день",
)

DELAY_RE = re.compile(
    r"\b(?:не\s+выдан\w*|две\s+недели|\d+\s+недел\w*|больше\s+\d+\s+дн\w*|"
    r"тишина|молчат|вс[её]\s+ещ[её]\s+нет|давно\s+заказал\w*|\d+-й\s+день|"
    r"неясно\s+когда\s+забирать|разные\s+ответы\s+о\s+готовности|"
    r"при\s+выдаче\s+не\s+нашли|не\s+совпадает\s+информация\s+о\s+готовности|"
    r"пока\s+нет\s+справки|когда\s+выдадут\s+справки,?\s+которые\s+заказывал\w*|"
    r"сроки\s+перечисления\s+\w+\s+стипендии)\b"
    r"|\bсправк\w*[^.!?]{0,80}\bнужн\w*\s+срочно[^.!?]{0,30}\bзаказ\b"
)
ROOM_MOVE_RE = re.compile(
    r"\b(?:перен[ео]с\w*[^.!?]{0,55}\b(?:ауд\w*|каб\w*|пар\w*|заняти\w*|[1-9]\d?[-–—]\d{2}|\d{3,4})\b|"
    r"(?:преподавател\w*|препод\w*)[^.!?]{0,25}\bжд[её]т\b|"
    r"висит\s+(?:старый\s+)?каб\w*|старая\s+аудитория|не\s+совпадает\s+с\s+сообщением\s+преподавателя)"
)
INFRASTRUCTURE_RE = re.compile(r"\b(?:розетк|выключател|щиток|щитк|электрощит|залива|прорвало|кипяток|сорвало\s+кран|кран\s+сорвало)\w*")
DORM_RE = re.compile(r"общежит|общаг|яшина|душевой|принять душ")

SUGGESTION_MARKERS = (
    "предлагаю",
    "было бы здорово",
    "было бы удобно",
    "хотелось бы больше столов",
    "хотелось бы подписаться на общий календарь",
    "хочется велопарковку",
    "идея:",
    "просит выделить",
    "просим открыть",
    "можно увеличить число мест",
    "можно организовать доступ к свободным",
    "можно сделать общий календарь",
    "можно оборудовать несколько точек зарядки",
    "можно добавить в личный кабинет напоминания",
    "нужны дополнительные места для индивидуальной работы",
    "нужен общий календарь",
    "нужен единый список дат",
    "нужны доступные розетки для студентов в холле",
    "не хватает мест зарядить телефон",
    "негде подключить ноутбук к зарядке",
)

PURE_FAQ_PATTERNS = (
    re.compile(r"\bкак\s+(?:перевестись|получить|заказать|оформить|подать|восстановить|обновить|войти\s+в\s+лань|подключиться|пользоваться\s+ланью)", re.IGNORECASE),
    re.compile(r"\bгде\s+(?:в\s+[\w\s]{1,35}\s+)?(?:получить|оформить|посмотреть|уточнить|принимают|взять\s+образец|условия\s+подачи|актуальный\s+порядок)", re.IGNORECASE),
    re.compile(r"\b(?:какие\s+доки|какие\s+документы\s+(?:(?:сейчас\s+)?нужны|собирать)|к\s+кому\s+идти)\b", re.IGNORECASE),
    re.compile(r"\bдо\s+какого\s+числа\s+подавать", re.IGNORECASE),
    re.compile(r"\bможно\s+ли\s+(?:подать\s+тезисы|читать\s+учебники\s+лани|подключить)", re.IGNORECASE),
    re.compile(r"\bзабыл\s+пароль\b|\bне\s+могу\s+вспомнить\s+данные\s+для\s+входа\b", re.IGNORECASE),
    re.compile(r"\bхотелось\s+бы\s+уточнить\s+состав\b|\bнужна\s+информация\s+о\s+порядке\b", re.IGNORECASE),
    re.compile(r"\bне\s+нашел\s+(?:образец\s+заявления|информацию\s+о\s+декабрьском|программу\s+завтрашнего)", re.IGNORECASE),
    re.compile(r"\bнет\s+актуального\s+объявления\s+о\s+приеме\s+заявлений\s+на\s+матпомощь\b", re.IGNORECASE),
    re.compile(r"\bв\s+разделе\s+матпомощи\s+только\s+прошлые\s+сроки\b|\bстуденты\s+спрашивают\s+о\s+сроках\s+материальной\s+помощи\b", re.IGNORECASE),
    re.compile(r"\bкуда\s+подавать\s+заявление\s+на\s+академ\b|\bкуда\s+обратиться\s+за\s+академом\b|\bпорядок\s+академического\s+отпуска\b|\bдействий\s+для\s+академического\s+отпуска\b|\bобразец\s+заявления\s+на\s+академический\s+отпуск\b", re.IGNORECASE),
    re.compile(r"\bдоступ\s+к\s+электронным\s+учебникам\s+лани\s+с\s+домашнего\b|\bполучить\s+доступ\s+вне\s+вуза\b|\bдома\s+лань\s+просит\s+авторизацию\b|\bо\s+входе\s+в\s+лань\s+из\s+дома\b|\bзарегистрироваться\s+в\s+эбс\s+лань\s+для\s+удаленного\b", re.IGNORECASE),
    re.compile(r"\bсколько\s+дней\s+делается\s+справка\b|\bуточнить\s+график\b", re.IGNORECASE),
)

STRONG_INCIDENT_MARKERS = (
    "нет питания",
    "неисправ",
    "пропал",
    "не работает",
    "не открывается",
    "не запускается",
    "не включается",
    "не загружается",
    "не загружаются",
    "выдает ошибку",
    "выдаёт ошибку",
    "возвращает ошибку",
    "ошибка запуска",
    "вылетает",
    "зависает",
    "завис",
    "черный экран",
    "чёрный экран",
    "синий",
    "нет сигнала",
    "не показывает",
    "отключается",
    "обрываются",
    "обрывов",
    "переподключается",
    "без доступа к сети",
    "ничего не грузится",
    "не пускает",
    "возвращает на страницу входа",
    "опять окно входа",
    "бесконечно крутится",
    "радиаторы не греют",
    "холодно",
    "ледяные",
    "капает",
    "лужа",
    "течет",
    "течёт",
    "пропала вода",
    "нет воды",
    "сухо",
    "нет горячей воды",
    "вода холодная",
    "вода едва теплая",
    "не горит",
    "не горят",
    "перегорел",
    "мигают",
    "моргает",
    "темно",
    "сломал",
    "сломан",
    "шатается",
    "шатаются",
    "непригодны",
    "отклеилась",
    "трещина",
    "урна переполнена",
    "не закрывается",
    "не поворачивается",
    "дует",
    "сквозняк",
    "застряла",
    "очередь",
    "долго ждать",
    "скопилось много",
    "терминал",
    "не прошла оплата",
    "не считывается карта",
    "числится за мной",
    "не отмечен возврат",
    "возврат от 28 числа не отражен",
    "книга не возвращена",
    "еще на руках",
    "неисправен сканер",
    "два зачета",
    "две аттестации",
    "две пары",
    "две группы",
    "две разные дисциплины",
    "конфликт аудиторий",
    "конфликт времени",
    "занята другой группой",
    "старая аудитория",
    "разное время начала",
    "два расписания показывают разное",
    "начало в 9, онлайн в 10",
    "первая пара в 9, в кабинете в 10",
    "время первой пары различается",
    "противоречивая",
    "разные сроки подачи",
    "две даты",
    "в новости 5 число, в документе 7",
    "в анонсе конкурса тезисы до 5",
    "не сохраняется анкета",
    "отправка заявки не проходит",
    "пустая страница",
    "подтверждение записи на семинар отсутствует",
    "нет подтверждений участия",
    "уведомление не пришло",
    "письма нет",
    "не пришло подтверждение",
    "неясно зарегистрирован ли я на семинар",
    "разные требования к заявлению",
    "один порядок перевода, в деканате объяснили иначе",
    "две разные версии перечня документов",
    "просят дополнительные документы, а на сайте их не нашел",
    "нет методички",
    "не вижу задания",
    "не выдали инструкцию",
    "не нашли файл задания",
    "нет материала к следующей лабораторной",
    "не опубликовано задание",
    "материалов нет",
    "не можем скачать методичку",
    "нет инструкции",
    "опечатка в названии",
    "ошибка в названии секции",
    "нет ссылки на дистанционное",
    "не указана фамилия преподавателя",
)


def strip_polite_boilerplate(text: str) -> str:
    """Remove polite greetings and trailing 'Подскажите, куда обратиться?' noise."""
    cleaned = (text or "").strip()
    for _ in range(2):
        cleaned = POLITE_PREFIX_RE.sub("", cleaned).strip()
    for _ in range(2):
        cleaned = POLITE_SUFFIX_RE.sub(" ", cleaned).strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;:-")
    return cleaned or (text or "").strip()


def parse_timestamp_minutes(ts: str) -> Optional[int]:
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


def extract_calendar_day(ts: str) -> Optional[str]:
    s = (ts or "").strip()
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    m2 = re.match(r"^(\d{2})\.(\d{2})\.(\d{4})", s)
    if m2:
        return f"{m2.group(3)}-{m2.group(2)}-{m2.group(1)}"
    return None


def extract_room(text: str, explicit_room: Optional[str]) -> Optional[str]:
    if explicit_room and explicit_room.strip():
        val = explicit_room.strip()
        mh = HYPHEN_ROOM_TEXT_RE.search(val)
        if mh:
            return mh.group(1).lower().replace("–", "-").replace("—", "-")
        m = re.search(r"(\d{2,4}[а-яa-z]?)", val, re.IGNORECASE)
        return m.group(1).lower() if m else val.lower()

    mh = HYPHEN_ROOM_TEXT_RE.search(text or "")
    if mh:
        return mh.group(1).lower().replace("–", "-").replace("—", "-")

    for pat in ROOM_PATTERNS:
        m = pat.search(text or "")
        if m:
            return m.group(1).lower()

    low = (text or "").lower()
    if "лифт" in low:
        return "лифт"
    return None


def extract_floor(text: str) -> Optional[int]:
    for pat, fl in FLOOR_PATTERNS:
        if pat.search(text or ""):
            return fl
    return None


def normalize_building(text: str, explicit_building: Optional[str], room: Optional[str] = None) -> Optional[str]:
    return resolve_chsu_building(text, explicit_building, room)


def extract_class_period(text: str) -> Optional[int]:
    for pat, period in CLASS_PERIOD_PATTERNS:
        if pat.search(text or ""):
            return period
    return None


def classify_intent(core_text: str, is_safety: bool, is_conflict: bool) -> IntentType:
    if is_safety or is_conflict:
        return "incident"
    low = core_text.lower()
    if DELAY_RE.search(low) or any(m in low for m in DELAY_MARKERS):
        return "process_delay"
    if any(m in low for m in SUGGESTION_MARKERS):
        return "suggestion"
    if not ROOM_MOVE_RE.search(low) and not any(inc in low for inc in STRONG_INCIDENT_MARKERS):
        if any(pat.search(low) for pat in PURE_FAQ_PATTERNS) or any(
            q in low for q in ("где посмотреть", "сколько дней")
        ):
            return "faq"
    return "incident"


def classify_topic(
    core_text: str,
    building: Optional[str],
    room: Optional[str],
    intent_type: IntentType,
    is_safety: bool,
    is_conflict: bool,
) -> tuple[str, list[str]]:
    """Determine fine-grained ChSU topic + compatibility service_tags."""
    if is_safety:
        return "safety_elec", ["safety_elec"]
    if is_conflict:
        return "conflict_ethics", ["conflict_ethics"]

    low = core_text.lower()
    b_low = (building or "").lower()

    # 1. Suggestions first so "розетки в холле" or "календарь конкурсов" go to proper suggestion topics
    if intent_type == "suggestion":
        if any(w in low for w in ("заряд", "заряж", "розетки для студентов")):
            return "suggest_charging", ["coworking", "suggest_charging"]
        if any(w in low for w in ("календар", "дедлайны конкурсов", "единый список дат", "одном месте")):
            return "suggest_calendar", ["suggest_calendar"]
        if any(w in low for w in ("каталог студенческих проектов", "проектных команд")):
            return "suggest_projects", ["suggest_projects"]
        if any(w in low for w in ("напоминания о сроках", "в личный кабинет")):
            return "suggest_digital", ["suggest_digital"]
        if any(w in low for w in ("мест", "зону для подготовки", "столов", "свободным учебным помещениям", "коворкинг", "переговорн")):
            return "suggest_study_space", ["coworking", "suggest_study_space"]
        return "suggest_campus", ["suggest_campus"]

    in_dorm = bool(DORM_RE.search(f"{b_low} {low}"))
    if INFRASTRUCTURE_RE.search(low):
        if in_dorm:
            return "dorm_repair", ["furniture", "dorm_repair"]
        return "campus_maint", ["campus_maint"]

    # 2. Canteen & Catering (D09) — guard against "после обеда"!
    if ("пищеблок" in low or "пищеблок" in b_low or "кишиев" in low or "киевск" in low or "столов" in low or "столов" in b_low
            or ("обед" in low and "после обеда" not in low and "до обеда" not in low) or "поесть" in low):
        if any(w in low for w in ("терминал", "оплата картой", "оплатить обед", "считывается карта", "принимает оплату")):
            return "canteen_terminal", ["canteen", "canteen_terminal"]
        if any(w in low for w in ("очеред", "долго ждать", "скопилось много", "ускорить обслуживание", "перемена закончилась", "не успели поесть", "у кассы столовой")):
            return "canteen_queue", ["canteen", "canteen_queue"]
        return "canteen_other", ["canteen", "canteen_other"]

    # 3. Dormitory on Lva Yashina 31 (D06)
    if in_dorm:
        if any(w in low for w in ("горяч", "душ", "вода холодная", "вода едва теплая")):
            return "dorm_water", ["hot_water", "dorm_water"]
        if any(w in low for w in ("ламп", "освещени", "темно", "свет")):
            return "dorm_lighting", ["lighting", "dorm_lighting"]
        return "dorm_repair", ["furniture", "dorm_repair"]

    # 4. Library & EBS Lan (D07)
    if any(w in low for w in ("лань", "лани", "ланью", "эбс")):
        if intent_type == "faq" or any(w in low for w in ("из дома", "вне вуза", "вне корпуса", "домашнего", "удаленного доступа", "просит авторизацию")):
            return "ebs_lan_remote", ["ebs_lan_remote"]
        return "ebs_lan_error", ["ebs_lan_error"]
    if "библиотек" in b_low or any(w in low for w in ("сдал книгу", "книга не возвращена", "книги сдавали", "возврат книг", "возврат от 28", "вернул учебник", "числится за мной")):
        if "сканер" in low:
            return "library_catalog", ["library_catalog"]
        return "library_return", ["library_return"]
    if any(w in low for w in ("в каталоге учебник", "в каталоге у одной книги", "год издания", "читальном зале")):
        return "library_catalog", ["library_catalog"]

    # 5. Financial aid & Stipends (D05 / D13)
    if any(w in low for w in ("матпомощ", "материальной помощи", "материальную помощь", "социальной стипендии", "приеме заявлений на помощь")):
        return "financial_aid", ["stipend", "financial_aid"]
    if any(w in low for w in ("стипенди", "стипух", "выплат", "бухгалтери")) or re.search(
        r"\bстудент\w*[^.!?]{0,40}\bнет\s+поступлени\w*\s+за\s+\w+", low
    ):
        return "stipend_payout", ["stipend", "stipend_payout"]
    if any(w in low for w in ("студенческий билет", "студбилет")):
        return "student_card", ["student_card"]

    # 6. Student records / Certificates / Academic leave / Transfer (D04)
    if any(w in low for w in ("академического отпуска", "академический отпуск", "заявление на академ", "за академом")):
        return "academic_leave", ["certificate", "academic_leave"]
    if any(w in low for w in ("перевод", "перевестись", "восстановлении после отчисления", "приказа о зачислении", "личном деле студента", "требования к заявлению", "дополнительные документы")):
        return "transfer_docs", ["certificate", "transfer_docs"]
    if re.search(r"успеваемост|выписк[^.!?]{0,45}оценок|с\s+оценками|ведомост", low):
        return "certificate_grades", ["certificate", "certificate_grades"]
    if any(w in low for w in ("справк", "выписк", "военкомат")):
        return "certificate_study", ["certificate", "certificate_study"]

    # 7. Science, Conferences, Seminars, Theses (D08)
    if any(w in low for w in ("тезис", "дедлайн научного конкурса", "в новости 5 число", "какая дата подачи верная")):
        return "conf_thesis_dates", ["science", "conf_thesis_dates"]
    if any(w in low for w in ("семинар", "подтверждение записи", "нет подтверждений участия", "форма приняла данные, уведомление не пришло")):
        return "seminar_confirm", ["science", "seminar_confirm"]
    if any(w in low for w in ("конференци", "анкета конференции", "по ссылке на регистрацию", "отправка заявки не проходит")):
        if "сертификате" in low:
            return "science_other", ["science"]
        return "conf_reg_error", ["science", "conf_reg_error"]
    if any(w in low for w in ("научн", "грант", "олимпиад")):
        return "science_other", ["science"]

    # 8. Schedule, Room Moves, Exams, Missing Course Lab Manuals (D03)
    if any(w in low for w in ("базам данных", "по бд", "в курсе бд", "методичк", "инструкцию к лабораторной", "задания на практику", "файл задания", "материал к следующей лабораторной", "не опубликовано задание", "нет инструкции в разделе дисциплины", "в разделе дисциплины нет инструкции", "материала к лабораторной", "дистанционное занятие", "ликвидации задолженности", "рабочую программу дисциплины")):
        if "рабочую программу дисциплины" in low:
            return "ucomplex_web", ["ucomplex_web"]
        return "course_materials_missing", ["schedule", "course_materials_missing"]
    if any(w in low for w in ("два зачета", "совпали зачеты", "конфликт времени зачетов", "две аттестации", "время аттестации", "оба зачета", "какой зачет")):
        return "exam_conflict", ["schedule", "exam_conflict"]
    if ROOM_MOVE_RE.search(low):
        return "room_move", ["schedule", "room_move"]
    if any(w in low for w in ("расписани", "накладк", "две группы", "две пары", "две разные дисциплины", "конфликт аудиторий", "занята другой группой", "на стенде", "первая пара в 9", "время первой пары", "занятие закончилось позже", "не хватает мест для одной группы")):
        return "schedule_conflict", ["schedule", "schedule_conflict"]

    # 9. Lab IDE / Software crash in computer class (D11)
    if any(w in low for w in ("среда разработки", "редактор кода", "ошибка запуска редактора", "python ide", " ide ", "программа для практики не открывается")):
        return "lab_ide", ["lab_ide"]

    # 10. UComplex Course File Opening Error vs Auth/Login vs Local Room Network
    if any(w in low for w in ("материал дисциплины", "ее материалы не загружаются", "при открытии материала", "файл из курса в юкомплексе", "файл из раздела дисциплины")) or re.search(
        r"\bучебн\w*\s+материал\w*", low
    ):
        return "ucomplex_materials", ["ucomplex_materials"]

    if any(w in low for w in (
        "пароль", "логин", "авторизац", "окно входа", "страницу входа", "крутится вход",
        "не пускает", "с телефона и дома не получается войти", "даже через мобильный интернет",
        "вспомнить данные для входа", "заблокировали учётк", "заблокировали учетк",
    )):
        return "ucomplex_auth", ["ucomplex_auth"]

    # 11. Classroom Projector & PC Hardware (D12)
    if any(w in low for w in ("проектор", "hdmi", "слайд", "экран синий", "нет сигнала", "вывести презентацию", "без презентации", "экран пустой")):
        return "projector", ["projector"]
    if any(w in low for w in ("системный блок", "черный экран после запуска", "рабочая станция", "зависает при включении", "завис на загрузке", "завис компьютер", "не запускается компьютер", "запустить компьютер", "рабочий стол на пк", "клавиатур", "мыш", "флешка", "bluetooth", "системное время")):
        return "pc_hw", ["pc_hw"]
    if any(w in low for w in ("звук в наушниках", "микрофон", "колонк")):
        return "audio", ["audio"]
    if any(w in low for w in ("принтер", "печатает")):
        return "printer", ["printer"]

    # 12. Wi-Fi / Internet / Room UComplex access
    if any(w in low for w in (
        "интернет", "интерент", "вайфай", "wi-fi", "wifi", "нет сети", "сеть перестала",
        "сеть в кабинете", "пропала сеть", "отвалилась сеть", "без доступа к сети",
        "ничего не грузится", "сайты не открываются", "обычные сайты", "загрузки обрываются",
        "онлайн-тест из-за обрывов", "связь то есть то нет", "связь исчезла", "потеряли подключение",
    )):
        return "wifi_net", ["wifi_net"]

    if any(w in low for w in ("ucomplex", "юкомплекс", "личный кабинет", "портал")):
        return "ucomplex_web", ["ucomplex_web"]

    # 13. Building Infrastructure & Maintenance (D02)
    if any(w in low for w in ("отоплени", "батаре", "радиатор", "холодно", "ледян", "в куртках")):
        return "heating", ["heating"]
    if any(w in low for w in ("капает", "лужа под потолком", "мокрая потолочная", "потолок намок", "течет сверху", "протечк")):
        return "roof_leak", ["plumbing", "roof_leak"]
    if any(w in low for w in ("сануз", "туалет", "кран", "раковин", "помыть руки", "водоснабжение")):
        return "restroom_water", ["plumbing", "restroom_water"]
    if any(w in low for w in ("горячей воды", "горячую воду", "горячая вода")):
        return "dorm_water", ["hot_water", "dorm_water"]
    if any(w in low for w in ("освещени", "ламп", "светильник", "не горит свет", "темно", "из-за света")):
        return "lighting", ["lighting"]
    if any(w in low for w in ("окно", "окна", "оконную", "створка", "дует", "сквозняк", "ручка двери", "закрывается дверь", "замок", "жалюзи")):
        return "window_door", ["furniture", "window_door"]
    if any(w in low for w in ("стул", "сиденья", "мебель", "парт", "кромка", "доску", "доска", "лифт")):
        if "лифт" in low:
            return "elevator", ["elevator"]
        return "furniture", ["furniture"]
    if any(w in low for w in ("ступеньк", "трещина", "урна")):
        return "campus_maint", ["furniture", "campus_maint"]

    return "general", []


def compute_dedup_key(appeal: AppealIn, room: Optional[str], building: Optional[str]) -> str:
    ext = (appeal.external_id or "").strip()
    if ext:
        return ext
    norm_text = re.sub(r"\s+", " ", (appeal.text or "").strip().lower())
    raw = f"{norm_text}|{(appeal.timestamp or '').strip()}|{building or ''}|{room or ''}"
    return "hash_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def normalize_appeal(appeal: AppealIn) -> NormalizedAppeal:
    redacted_text, pii_detected = redact_pii(appeal.text)
    clean_core = strip_polite_boilerplate(redacted_text)
    is_safety = detect_safety_critical(appeal.text)
    is_conflict = detect_sensitive_conflict(appeal.text, appeal.is_anonymous)
    room = extract_room(redacted_text, appeal.room)
    building = normalize_building(appeal.text, appeal.building, room)
    floor = extract_floor(appeal.text)
    class_period = extract_class_period(appeal.text)
    intent_type = classify_intent(clean_core, is_safety, is_conflict)
    topic, service_tags = classify_topic(clean_core, building, room, intent_type, is_safety, is_conflict)
    category = TOPIC_REGISTRY.get(topic, TOPIC_REGISTRY["general"])[0]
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
        calendar_day=extract_calendar_day(appeal.timestamp),
        raw_text=appeal.text,
        clean_core_text=clean_core,
        redacted_text=redacted_text,
        pii_detected=pii_detected,
        building=building,
        room=room,
        floor=floor,
        class_period=class_period,
        topic=topic,
        category=category,
        intent_type=intent_type,
        service_tags=service_tags,
        is_safety_critical=is_safety,
        is_sensitive_conflict=is_conflict,
        missing_fields=missing_fields,
        author_role=appeal.author_role or "student",
        channel=appeal.channel or "web_form",
        data_origin=appeal.data_origin or "live_intake",
    )
