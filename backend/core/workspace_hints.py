"""Staff-facing guidance derived from the recorded case and its history."""

import re
from datetime import datetime, timezone

from backend.core.privacy import redact_pii
from backend.core.schemas import StaffCaseHints, StaffPostCloseQuestion

SERVICE_NAMES = {
    "academic_leave": "Академический отпуск",
    "certificate_grades": "Справка об успеваемости",
    "certificate_study": "Справка об обучении",
    "transfer_docs": "Документы для перевода",
}


def clean_text(text: str | None) -> str | None:
    return redact_pii(text)[0] if text else None


def request_date(row) -> str:
    return (row["first_appeal_at"] or row["created_at"])[:10]


def location_or_service(row) -> str:
    room = clean_text(row["room"])
    site = ", ".join(filter(None, (clean_text(row["building"]), f"Помещение {room}" if room else None)))
    service = SERVICE_NAMES.get(row["topic"]) or clean_text(row["category"])
    return site or f"{service} · {request_date(row)}"


def priority_rationale(row, priority_label: str) -> str:
    signals = []
    if row["is_safety_critical"]:
        signals.append("Опасность для людей")
    elif row["priority"] in ("critical", "high"):
        signals.append(f"{priority_label} приоритет")
    count = row["appeal_count"]
    noun = "обращений"
    if not 11 <= count % 100 <= 14:
        if count % 10 == 1:
            noun = "обращение"
        elif count % 10 in (2, 3, 4):
            noun = "обращения"
    signals.append(f"{count} {noun}")
    if row["is_possible_recurrence"]:
        signals.append("возможный повтор")
    elif row["is_recurring_wave"]:
        signals.append("повторная волна")
    if row["intent_type"] == "process_delay":
        signals.append("сообщение о задержке")
    return " · ".join(signals)


def case_hints(row, *, private: bool) -> StaffCaseHints:
    topic = row["topic"]
    hypothesis = None
    if row["is_safety_critical"]:
        steps = ["Обеспечьте безопасность людей и ограничьте доступ к опасному месту.",
                 "Передайте место и наблюдаемый признак ответственной дежурной службе."]
        verification = "Получите у ответственной службы подтверждение устранения опасности перед открытием доступа."
    elif private:
        steps = ["Изучите обращение конфиденциально. При необходимости запросите недостающие сведения.",
                 "Зафиксируйте проверенные факты и подготовьте ответ заявителю."]
        verification = "Сверьте ответ с установленными фактами и зафиксируйте принятое решение."
    elif topic in {"wifi_net", "ucomplex_web"}:
        steps = ["Воспроизведите указанный сбой и сравните работу сервиса с другой сети или устройства."]
        verification = "Повторите исходное действие в тех же условиях и зафиксируйте результат."
        if topic == "wifi_net":
            hypothesis = "Сбой может быть связан с локальным сегментом сети."
    elif row["intent_type"] == "process_delay" or (not row["building"] and not row["room"]):
        steps = ["Найдите запрос по услуге и дате. Сверьте его текущий статус с учётной системой."]
        verification = "Проверьте, что результат услуги доступен заявителю и статус запроса обновлён."
    else:
        steps = ["Проверьте описанный симптом на указанном месте и зафиксируйте выполненные действия."]
        verification = "Повторите проверку на месте в условиях, описанных в обращениях."
    if row["is_possible_recurrence"] and not private:
        steps.append("Сопоставьте текущий симптом с результатом и проверкой предыдущего дела.")
    return StaffCaseHints(
        what_to_do=steps, how_to_verify=verification,
        cause_hypothesis=hypothesis, is_hypothesis=hypothesis is not None,
    )


_VERIFIED = re.compile(
    r"провер|тест|свер|убед|воспроизв|подтверж|контрол|замер|пинг|ping|"
    r"работает|заработ|подключи[лс]|открыл|доступ[а-яё]* восстанов|успешн|"
    r"получ[еи]|выдан|выда[лн]|отправ|готов[аоы]?\b",
    re.IGNORECASE,
)
_CAUSE = re.compile(
    r"причин|из-за|вследствие|оказал|выяв|неисправ|обрыв|перегруз|сгоре|поврежд|"
    r"сбой|ошибк|отключ|перезапуст|перезагруз|замен|почин|устрани|обнови|настро",
    re.IGNORECASE,
)


def post_close_questions(row, summary: str, *, private: bool) -> list[StaffPostCloseQuestion]:
    questions = []
    if not _VERIFIED.search(summary):
        if row["is_safety_critical"]:
            question = "Чем подтвердили, что место снова безопасно для людей?"
        elif private:
            question = "Как подтвердили факты, на которых основан ответ заявителю?"
        elif row["topic"] in {"wifi_net", "ucomplex_web"}:
            question = "Удалось ли повторить исходное действие после восстановления доступа?"
        elif not row["building"] and not row["room"]:
            question = "Как проверили, что результат услуги доступен заявителю?"
        else:
            question = "Что показала контрольная проверка на месте?"
        questions.append(StaffPostCloseQuestion(id="verification", question=question))
    if not private and row["topic"] in {"wifi_net", "ucomplex_web"} and not _CAUSE.search(summary):
        questions.append(StaffPostCloseQuestion(
            id="cause", question="Если причину удалось установить, какой элемент вызвал сбой?",
        ))
    return questions


def recorded_verification(summary: str | None) -> str | None:
    if summary:
        return next((part for part in re.split(r"(?<=[.!?])\s+", summary) if _VERIFIED.search(part)), None)
    return None


def elapsed_label(start: str | None, end: str) -> str | None:
    if start is None:
        return None
    def as_utc(value: str):
        date = datetime.fromisoformat(value)
        return date if date.tzinfo else date.replace(tzinfo=timezone.utc)

    try:
        seconds = (as_utc(end) - as_utc(start)).total_seconds()
    except ValueError:
        return None
    if seconds < 0:
        return None
    if seconds >= 86400:
        return f"{int(seconds // 86400)} дн."
    if seconds >= 3600:
        return f"{int(seconds // 3600)} ч."
    if seconds >= 60:
        return f"{int(seconds // 60)} мин."
    return "Меньше минуты"
