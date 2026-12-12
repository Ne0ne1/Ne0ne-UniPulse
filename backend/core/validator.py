"""Stateless validation. History contains previous student messages only."""
import re

from backend.core import llm_gateway, security
from backend.core.normalizer import normalize_appeal
from backend.core.privacy import detect_safety_critical, redact_pii
from backend.core.schemas import AppealIn, ValidationResult, NormalizedAppeal

EXAMPLE = "Например, «В аудитории 3-21 не работает проектор»."
FAQ = re.compile(r"\b(?:справк\w*|стипенди\w*|эбс|лань|засел\w*|общежити\w*|расписани\w*)\b")
OFFTOPIC = re.compile(
    r"\b(?:(?:напиш|сдела|состав|сгенерир|подготов|сочин)\w*\s+(?:\w+\s+){0,3}"
    r"(?:реферат|код|эссе|сочинение|стих|курсовую|доклад|песню|программу)|реши\w*\s+(?:мне\s+)?"
    r"(?:уравнение|задачу|пример)|переведи\s+(?:мне\s+)?текст|какая\s+(?:сегодня\s+|завтра\s+)?погода|"
    r"прогноз погоды|что (?:там )?с погодой|поговори со мной|расскажи шутку|как (?:у тебя )?дела|расскажи анекдот|что приготовить|рецепт борща|посоветуй фильм)\b"
)
NOISE = re.compile(
    r"(?:привет\w*|ку|лол|тест\w*|test|проверка|здравствуйте|hello|hi|блин|бля\w*|хуй|нахуй|"
    r"фыва\w*|йцук\w*|asdf\w*|qwert\w*|апрол\w*)"
)
OBJECT = re.compile(r"\b(?:проектор|принтер|компьютер|доск|экран|ламп|свет|вайфай|wi[ -]?fi|интернет|"
                    r"розетк|кран|батаре|отоплен|двер|окн|лифт|вод[аы]|стул|стол\b|микрофон|кондиционер|мфу|ксерокс|сканер|ноутбук|колонк|монитор|мышк|клавиатур)")
PLACE = re.compile(r"\b(?:корпус\w*\s*№?\s*\d|ауд(?:итори\w*)?\.?\s*№?\s*\d|кабинет\w*\s*\d|"
                   r"общежити\w*|общаг\w*|столов\w*|библиотек\w*|спортзал\w*)")
VAGUE = re.compile(r"\b(?:не работает|не открывается|помогите|помощь|проблем\w*|сломал\w*|неисправ\w*|"
                   r"не знаю|что-то|опять|снова|беда|непонятно|ничего|плохо|не уточн\w*)\b")
DIGITAL = re.compile(r"\b(?:ucomplex|юкомплекс|личн\w+ кабинет\w*|сайт\w*|портал\w*)\b")


LOCATION_ONLY = re.compile(
    r"(?:в |на )?(?:ауд(?:итори[ия])?\.?|кабинет[е]?|комнат[ае]|корпус[е]?)?\s*№?\s*\d{1,4}(?:-\d{1,3})?[а-я]?"
)
SYMPTOM = re.compile(r"\b(?:холодно|жарко|теч[её]т|грязно|заливает|погас\w*|гудит|жу[её]т|зажевал\w*|перегрел\w*)\b")


def urgent(text: str) -> bool:
    return detect_safety_critical(text) or bool(re.search(r"(?<!не )\b(?:затопило|прорвало|бь[её]т током)\b", text.lower()))


def normalize_live(appeal: AppealIn) -> NormalizedAppeal:
    norm = normalize_appeal(appeal)
    if not norm.is_safety_critical and urgent(appeal.text):
        return norm.model_copy(update={"is_safety_critical": True, "intent_type": "incident"})
    return norm


def refusal(offtopic: bool) -> ValidationResult:
    return ValidationResult(
        validation_decision="reject_offtopic" if offtopic else "reject_noise",
        reason_code="outside_chsu" if offtopic else "empty_or_spam",
        user_message=("Я помогаю только по вопросам и проблемам ЧГУ." if offtopic else
                      "Опишите, пожалуйста, что случилось или какой у вас вопрос по ЧГУ."),
        example_hint=EXAMPLE,
    )


def formulate(parts: list[str], proposal: str) -> str:
    facts = list(dict.fromkeys(p.strip(" .!?") for p in parts if p.strip(" .!?")))
    source = " ".join(facts)
    # Fall back if a rewrite changes numbers, loses a negation or invents details.
    def words(value: str) -> set[str]:
        return set(re.findall(r"[а-яёa-z0-9-]+", value.lower()))

    fillers = {"помогите", "нужна", "помощь", "пожалуйста", "в", "аудитория", "аудитории"}
    if (proposal and len(proposal) <= 500 and words(proposal) - fillers == words(source) - fillers
            and re.findall(r"\d+", proposal) == re.findall(r"\d+", source)):
        return proposal

    # A standalone room number must remain recognizable by the normalizer after confirmation.
    locations = [p for p in facts if LOCATION_ONLY.fullmatch(p.lower())]
    details = [p for p in facts if p not in locations and p.lower() not in ("помогите", "нужна помощь")]
    generic = {"не работает", "опять сломалось", "проблема в корпусе"}
    if len(details) > 1 and details[0].lower() in generic:
        initial = details.pop(0).lower()
        if not (VAGUE.search(details[0].lower()) or SYMPTOM.search(details[0].lower())):
            if initial == "не работает":
                details[0] = "Не работает " + details[0]
            elif initial == "опять сломалось":
                details[0] = "Повторная неисправность — " + details[0]
            else:
                details[0] = "Проблема в корпусе — " + details[0]
    if not details:
        details = ["Нужна помощь"]
    elif len(details) == 1 and details[0].lower() in ("не знаю", "непонятно"):
        details = ["Нужна помощь, пока не могу уточнить подробности"]
    elif len(details) == 1 and len(details[0].split()) == 1 and OBJECT.search(details[0].lower()):
        details[0] = "Нужна помощь — " + details[0]
    for location in locations:
        if location[0].isdigit():
            location = "Аудитория " + location
        details.append(location)
    return ". ".join(p[:1].upper() + p[1:] for p in details) + "."


def validate_appeal(appeal: AppealIn, *, use_llm: bool = True) -> ValidationResult:
    blocked = security.check_input("\n".join([*appeal.clarification_history, appeal.text]))
    if blocked:
        return blocked
    current = appeal.text.strip()
    history = [] if appeal.confirmed_formulation else appeal.clarification_history
    step = max(appeal.clarification_step, len(history))
    parts = [*history, current]
    text = "\n".join(parts)
    low = " ".join(text.lower().split())
    if urgent(text):
        return ValidationResult(reason_code="safety")
    if OFFTOPIC.search(" ".join(current.lower().split())):
        return refusal(True)
    masked = re.sub(r"\[\w+_СКРЫТО\]", "", redact_pii(current)[0])
    plain = re.sub(r"[^a-zа-яё]+", " ", masked.lower()).strip()
    room_reply = step and re.fullmatch(r"\d{1,4}(?:-\d{1,3})?", current)
    if not room_reply and (len(plain) < 3 or all(NOISE.fullmatch(word) for word in plain.split())
                           or re.fullmatch(r"(.{1,3})\1{2,}", plain)):
        return refusal(False)

    norm = normalize_appeal(appeal.model_copy(update={"text": text}))
    if not step and OBJECT.search(low) and SYMPTOM.search(low) and norm.topic == "general":
        return ValidationResult()
    if norm.is_sensitive_conflict:
        return ValidationResult(reason_code="sensitive")
    if FAQ.search(low) and (norm.intent_type == "faq" or not VAGUE.search(low)) and not OBJECT.search(low):
        return ValidationResult(reason_code="faq")

    located = bool(norm.building or (norm.room and norm.room != "лифт") or PLACE.search(low) or room_reply)
    remote = bool(DIGITAL.search(low))
    physical = bool(OBJECT.search(low) or SYMPTOM.search(low))
    # A campus name can itself select a routing topic without describing a defect.
    location_only = VAGUE.sub("", PLACE.sub("", low))
    no_issue = not re.sub(r"\b(?:в|на|у|там|тут|это|что|то|с|аудитории|корпусе)\b|[^а-яёa-z]", "", location_only)
    specific = physical or remote or (norm.topic != "general" and not no_issue)
    complete = specific and (located or remote or not physical and not VAGUE.search(low))
    if not step and complete:
        return ValidationResult(reason_code="confirmed" if appeal.confirmed_formulation else "")
    prediction = None
    if use_llm and not appeal.confirmed_formulation and (not specific or step):
        prediction = llm_gateway.validate_ambiguous_request(text)
    decision, proposal = prediction or ("", "")
    if not specific and not no_issue and decision in ("reject_noise", "reject_offtopic") and not step:
        return refusal(decision == "reject_offtopic")
    if not specific and not no_issue:
        complete = (decision == "valid" and (located or not VAGUE.search(low))) or (
            not decision and not VAGUE.search(low) and len(plain.split()) >= 4
            and (located or bool(re.search(r"чгу|университет|студент|кафедр|деканат|преподавател|экзамен|зач[её]т", low)))
        )
    if appeal.confirmed_formulation:
        return ValidationResult(validation_decision="valid" if complete else "needs_review",
                                needs_review=not complete, reason_code="confirmed")
    if step and (complete or step >= 2):
        return ValidationResult(validation_decision="ready_to_confirm", next_clarification_step=step,
                                suggested_formulation=formulate(parts, proposal))
    if complete:
        return ValidationResult()
    ask_location = not located and (specific or step == 1)
    return ValidationResult(
        validation_decision="needs_clarification", next_clarification_step=step + 1,
        clarification_question=("Где это произошло (номер аудитории или кабинета)?" if ask_location
                                else "Что именно случилось или не работает?"),
    )
