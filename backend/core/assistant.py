"""Student self-service. Only verified KB facts may reach an answer."""
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from backend.core import llm_gateway, security
from backend.core.normalizer import normalize_appeal
from backend.core.privacy import detect_sensitive_conflict, redact_pii
from backend.core.rag import get_kb
from backend.core.schemas import (
    AppealIn, AssistantAnswer, AssistantChatRequest, AssistantChatResponse, ValidationResult,
)
from backend.core.validator import urgent, validate_appeal


@dataclass(frozen=True)
class Guide:
    pattern: str
    title: str
    department: str
    summary: str
    steps: tuple[str, ...]
    evidence: tuple[str, ...]
    followup: str


# Each paraphrase is enabled only while the matching official snippet contains its facts.
GUIDES = {
    "reg-02": Guide(
        r"справк|справок|certificate", "Справка об обучении", "Отдел студенческих кадров (D04)",
        "Справку можно заказать в UComplex или в деканате.",
        ("В UComplex откройте «Документы / Справки» и закажите справку об обучении.",
         "Если удобнее обратиться лично, закажите справку в деканате или дирекции института."),
        ("Справку об обучении можно заказать в деканате (дирекции института) или в ЭИОС UComplex",
         "Документы / Справки", "5 рабочих дней", "Отдел студенческих кадров, D04"),
        r"срок|дней|долго|сколько ждать|деканат|заказать|где оформ|какой раздел|кто отвеч|через ucomplex",
    ),
    "reg-06": Guide(
        r"эбс|\bлан[ьи]|ebs_lan", "Доступ к ЭБС «Лань» из дома", "Библиотека ЧГУ (D07)",
        "Для удалённого доступа есть два варианта.",
        ("Пройдите первичную регистрацию из сети ЧГУ.",
         "Другой вариант — подтвердите профиль через Библиотеку ЧГУ на ул. А. Шерипова, 32."),
        ("первичную регистрацию из сети ЧГУ", "подтвердить профиль через Библиотеку ЧГУ", "Шерипова, 32 — D07"),
        r"дома|удал[её]н|регистрац|адрес|подтверд|где библиотек",
    ),
    "reg-07": Guide(
        r"стипенди|матпомощ|материальн\w* помощ|financial_aid|stipend_payout", "Стипендия и материальная помощь",
        "Отдел по воспитательной и социальной работе (D05)",
        "Назначение социальной стипендии и перечисление денег на карту проверяют разные подразделения.",
        ("По вопросу назначения социальной стипендии или заявления на материальную помощь обратитесь в D05.",
         "Если стипендия уже назначена, перечисление на карту проверяет бухгалтерия (D13) совместно с D05."),
        ("Назначение социальной стипендии", "приём заявлений на материальную помощь",
         "Отдел по воспитательной и социальной работе (D05)", "перечисления назначенной стипендии на карту", "D05 + D13"),
        r"куда обращ|кто отвеч|кто провер|на карту|куда пода",
    ),
    "reg-08": Guide(
        r"академ(?:а|ом|ический отпуск|ического отпуска|ическом отпуске)?\b|перевод|перевест|восстановлени|academic_leave|transfer_docs",
        "Академический отпуск, перевод и восстановление", "Отдел студенческих кадров (D04)",
        "В регламенте указано, где получить формы заявлений. Сам перечень документов в нём не приведён.",
        ("Уточните актуальный список документов в деканате.",
         "Запросите форму заявления в деканате или в Отделе студенческих кадров."),
        ("перечень документов и формы заявлений", "академический отпуск", "деканат и Отдел студенческих кадров (D04)"),
        r"где взять|куда обращ|кто отвеч|деканат",
    ),
    "reg-03": Guide(
        r"расписани|schedule_conflict", "Расписание занятий", "Учебно-методическое управление (D03)",
        "В регламенте указано, кто координирует расписание. Прямой ссылки на расписание группы в нём нет.",
        ("Уточните расписание своей группы в дирекции института или деканате.",
         "О пересечении пар или переносе аудитории сообщите в Учебно-методическое управление."),
        ("расписания занятий", "переносов аудиторий", "Учебно-методическое управление (D03)", "деканатом"),
        r"кто отвеч|куда обращ|кто координирует",
    ),
    "reg-10": Guide(
        r"общежити|общаг|засел\w*|пересел\w*", "Общежитие ЧГУ (ул. Льва Яшина, 31)", "Общежитие ЧГУ (D06)",
        "Вопросы заселения и проживания в общежитии решаются через администрацию общежития (D06) и D05.",
        ("По заселению и правилам проживания обратитесь в администрацию общежития на ул. Льва Яшина, 31 (D06) или в D05.",
         "Если в комнате бытовая поломка (вода, свет, сантехника), нажмите «Не помогло — создать обращение» и укажите этаж и комнату."),
        ("Общежитие ЧГУ им. А.А. Кадырова", "ул. Льва Яшина, 31", "D06"),
        r"засел|адрес|куда обращ|кто отвеч|правил|комнат|этаж",
    ),
    "reg-11": Guide(
        r"(?:войти|вход\w*|зайти|парол\w*|логин\w*|авторизац\w*|восстанов\w*).{0,30}(?:ucomplex|юкомплекс|личн\w+ кабинет)|(?:ucomplex|юкомплекс|личн\w+ кабинет).{0,30}(?:войти|вход\w*|зайти|парол\w*|логин\w*|авторизац\w*|не могу)",
        "Вход в ЭИОС UComplex",
        "Отдел автоматизированных систем (D11)",
        "Перед отправкой заявки проверьте доступ по двум простым шагам.",
        ("Проверьте, открываются ли другие сайты: если не открывается ни один сайт, это сбой Wi-Fi аудитории (D12).",
         "Если интернет работает, откройте UComplex в режиме инкогнито или другом браузере и проверьте логин и пароль.",
         "Если пароль утерян или вход всё равно не работает, обратитесь в деканат или нажмите «Не помогло — создать обращение» (D11)."),
        ("ЭИОС UComplex", "открываются ли другие сайты", "D11"),
        r"парол|браузер|инкогнито|войти|зайти|логин|сброс|восстанов",
    ),
    "reg-12": Guide(
        r"(?:подключ\w*|настро\w*|парол\w*|войти|зайти).{0,30}(?:wi[ -]?fi|вай[ -]?фай|вайфа\w*)|(?:wi[ -]?fi|вай[ -]?фай|вайфа\w*).{0,30}(?:подключ\w*|настро\w*|парол\w*)",
        "Подключение к Wi-Fi ЧГУ",
        "Отдел телекоммуникаций и технического обеспечения (D12)",
        "Подключитесь к университетской сети и проверьте авторизацию.",
        ("Выберите университетскую сеть Wi-Fi ЧГУ и пройдите авторизацию.",
         "Если страницы не открываются, переподключитесь и проверьте сеть на другом устройстве.",
         "Если Wi-Fi не работает в конкретной аудитории, нажмите «Не помогло — создать обращение» и укажите номер аудитории (D12)."),
        ("Wi-Fi ЧГУ", "университетскую сеть", "D12"),
        r"подключ|сеть|переподключ|аудитор|парол",
    ),
    "reg-13": Guide(
        r"пропуск\w*|студенческ\w+\s+билет\w*|карт\w*\s+доступа",
        "Студенческий пропуск в корпуса ЧГУ",
        "Отдел студенческих кадров (D04)",
        "Оформление и восстановление пропуска выполняется через деканат и D04.",
        ("Обратитесь в деканат (дирекцию института) или Отдел студенческих кадров (D04) для оформления пропуска.",
         "При утере пропуска сообщите в деканат для блокировки старой карты и выпуска новой."),
        ("студенческого пропуска", "деканат", "D04"),
        r"утер|потеря|восстанов|деканат|оформ|новая карта",
    ),
    "reg-14": Guide(
        r"адрес\w*\s+(?:корпус\w*|чгу|главн\w+)|где\s+находит\w*\s+(?:главн\w+\s+корпус|корпус|библиотек)|куда\s+обрат\w*\s+по\s+учебн",
        "Адреса корпусов и поддержка ЧГУ",
        "Деканат института / справочная ЧГУ",
        "Основные корпуса ЧГУ находятся на ул. А. Шерипова, 32 и б-р Дудаева, 17.",
        ("Главный корпус и библиотека: ул. А. Шерипова, 32; учебный корпус: б-р Дудаева, 17; общежитие: ул. Льва Яшина, 31.",
         "По учебным вопросам обратитесь в деканат своего института или создайте обращение в UniPulse."),
        ("Шерипова, 32", "Дудаева, 17", "Льва Яшина, 31"),
        r"адрес|корпус|библиотек|общежит|деканат",
    ),
}
FAILURE = re.compile(
    r"ошибк|сбой|просроч|задерж|до сих пор|уже жду|не уда[её]тся|пропал|пересечени|накладк|"
    r"жалоб|прошу разобраться|отказали|неверн|сломал|не загружа|не зачисл|не дали|недоступ|не пуска|"
    r"не (?:работа|открыва|приш|приход|выда|выдаю|готов|перечисл|выплат|получ|поступ|пуска|отобража)|"
    r"(?:недел\w*|дней) назад|нет (?:стипенди|справк|доступа)|(?:стипенди\w*|справк\w*) нет"
)
ASK = re.compile(r"\b(?:как|где|когда|како\w*|каки\w*|куда|кто|сколько|можно|нужн\w*|документ\w*|"
                 r"срок\w*|порядок|доступ|хочу|подскажите|оформление|оформить|получение|получить|"
                 r"помоги\w*|забыл\w*|восстанов\w*|потерял\w*|утер\w*)\b|что делать|не могу|\?")
UNKNOWN = re.compile(r"военком|воинск|телефон|позвон|кабинет|номер комнат|паспорт|график|часы при[её]ма|стоимост|цена|родител")
ESCALATE = "Нажмите «Создать обращение», чтобы уточнить детали в профильном подразделении."


def topic_for(text: str) -> str | None:
    low = " ".join(text.lower().split())
    return next((key for key, guide in GUIDES.items() if key == low or re.search(guide.pattern, low)), None)


def is_complaint(text: str) -> bool:
    norm = normalize_appeal(AppealIn(text=text, external_id="", timestamp=""))
    return norm.intent_type == "process_delay" or bool(FAILURE.search(" ".join(text.lower().split())))


def is_self_service_faq(text: str) -> bool:
    topic = topic_for(text)
    if not topic:
        return False
    norm = normalize_appeal(AppealIn(text=text, external_id="", timestamp=""))
    # Room-specific outage (e.g. "в 305 не открывается UComplex") is a live incident, not FAQ self-service.
    if topic in {"reg-11", "reg-12"} and norm.room:
        return False
    return bool(ASK.search(text.lower()) and not urgent(text)
                and not detect_sensitive_conflict(text) and not is_complaint(text))


def routing_context(question: str, topic: str | None) -> str:
    """Expand colloquial terms for the existing department router only."""
    if topic == "reg-08" and re.search(r"\bакадем(?:а|ом)?\b", question.lower()):
        return "Академический отпуск"
    if topic == "reg-07" and not re.search(r"карт|перечисл|выплат|не приш|не поступ", question.lower()):
        return "Назначение социальной стипендии"
    return ""


def answer(
    question: str,
    topic: str | None,
    *,
    followup=False,
    ticket=False,
    history: list[dict[str, str]] | None = None,
) -> AssistantAnswer | None:
    if security.check_input(question) or topic not in GUIDES:
        return None
    guide = GUIDES[topic]
    results = get_kb().search(f"{guide.title}. {redact_pii(question)[0]}", top_k=20, min_score=0)
    source = next((s for s in results if s.doc_id == topic and s.source_type == "faq" and not s.is_demo
                   and urlsplit(s.source_url).netloc in {"chesu.ru", "www.chesu.ru"}
                   and s.source_url.startswith("https://")
                   and all(fact in s.title + " " + s.snippet for fact in guide.evidence)), None)
    if not source:
        return None
    low = question.lower()
    unknown = UNKNOWN.search(low) or (
        followup and not re.search(guide.followup, low) and not is_self_service_faq(question)
    )
    steps = list(guide.steps)
    summary = guide.summary
    department = guide.department
    llm_mode = "local_fallback"
    model_name: str | None = None
    if topic == "reg-07" and re.search(r"карт|перечисл|не приш|выплат|не поступ", low):
        department = "Бухгалтерия (D13) совместно с D05"
        steps = steps[1:]
    if ticket:
        summary = "Обращение зарегистрировано. " + summary
        steps = steps[:1]
    elif unknown:
        summary = "В базе ЧГУ нет точного ответа на этот вопрос. " + summary
        steps = [ESCALATE]
    else:
        if followup and topic == "reg-02" and re.search(r"срок|дней|долго|сколько ждать", low):
            summary = "Справку готовят 5 рабочих дней."
            steps = ["Если срок уже прошёл, нажмите «Создать обращение»."]
        elif followup and topic == "reg-06" and re.search(r"адрес|где библиотек|подтверд", low):
            steps = steps[1:]
        generated = llm_gateway.answer_student_question(
            question, source.title + ". " + source.snippet, steps, history=history,
        )
        if generated:
            summary, steps, model_name = generated
            llm_mode = llm_gateway.get_gateway_config().active_mode()
        else:
            selected = llm_gateway.select_faq_steps(question, source.title + ". " + source.snippet, steps)
            if selected:
                steps = [steps[i] for i in selected]
    return AssistantAnswer(
        title=guide.title, summary=summary, steps=steps, department_hint=department,
        sla_note="Срок подготовки — 5 рабочих дней." if topic == "reg-02" and "5 рабочих дней" not in summary else None,
        sources=[source], can_followup=not ticket, llm_mode=llm_mode, model=model_name,
    )


def chat(request: AssistantChatRequest) -> AssistantChatResponse | ValidationResult:
    for value in (request.question, request.topic_context or "", *(m.text for m in request.history)):
        if blocked := security.check_input(value):
            return blocked
    question = request.question.strip()
    validation = validate_appeal(AppealIn(text=question, external_id="", timestamp=""), use_llm=False)
    if validation.validation_decision in ("reject_noise", "reject_offtopic", "reject_security"):
        return validation
    context = [request.topic_context or "", *(m.text for m in reversed(request.history) if m.role != "assistant")]
    topic = topic_for(question) or next((key for text in context if (key := topic_for(text))), None)
    recommend = urgent(question) or is_complaint(question) or detect_sensitive_conflict(question)
    history_dicts = [{"role": m.role, "text": m.text} for m in request.history]
    result = None if recommend else answer(question, topic, followup=True, history=history_dicts)
    if result is None:
        result = AssistantAnswer(
            title="Уточнение по обращению", summary="Сведения по этому вопросу в базе ЧГУ не найдены.",
            steps=[ESCALATE], sources=[], department_hint="", can_followup=not recommend,
        )
    return AssistantChatResponse(assistant_answer=result, ticket_recommended=recommend)
