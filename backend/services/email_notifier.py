"""Official incident email with a fixed, depersonalized payload."""

import os
import re
import smtplib
import ssl
from contextlib import suppress
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from typing import Literal

from pydantic import BaseModel

from backend.core.campus import OFFICIAL_CHSU_BUILDINGS
from backend.core.normalizer import BUILDING_ALIASES

TriggerType = Literal["manual", "route", "escalate", "sla_breach", "urgent_auto", "resolved"]
DeliveryStatus = Literal["sent_smtp", "outbox_demo", "failed"]
DEFAULT_RECIPIENT = "isadadashev777@gmail.com"
KNOWN_BUILDINGS = {building for _, building in BUILDING_ALIASES} | set(OFFICIAL_CHSU_BUILDINGS)
TRIGGER_NOTES = {
    "manual": "Уведомление по инициативе сотрудника.",
    "route": "Проблема передана в ответственное подразделение.",
    "escalate": "Приоритет пересмотрен сотрудником.",
    "sla_breach": "Нарушение срока реагирования (SLA).",
    "urgent_auto": "Автоматическое срочное уведомление ИИ (высокий/критический приоритет).",
    "resolved": "Проблема отмечена как решённая — уведомление направлено автору.",
}
PRIORITY_LABELS = {
    "low": "Низкий", "medium": "Средний", "high": "Высокий", "critical": "Критический",
}


class OutboxEmailOut(BaseModel):
    id: int
    incident_id: int
    incident_title: str
    channel: Literal["email"]
    recipient: str
    subject: str
    body: str
    status: DeliveryStatus
    error_message: str | None
    trigger_type: TriggerType
    created_at: str


def mailbox(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    try:
        address = Address(addr_spec=value)
    except (HeaderParseError, ValueError):
        return None
    return value if address.username and address.domain and address.addr_spec == value else None


def resolve_recipient(recipient: str | None, escalation_contact: str | None) -> str:
    return recipient or mailbox(os.getenv("NOTIFY_TEST_EMAIL")) or mailbox(escalation_contact) or DEFAULT_RECIPIENT


def email_title(category: str, sensitive: bool) -> str:
    if sensitive:
        return "Чувствительное обращение (категория «Конфликт интересов»)"
    return f"Проблема категории «{category}»"


def build_email(incident, trigger: TriggerType) -> tuple[str, str]:
    # Incident titles, recommendations and staff notes can quote appeals.
    incident_id = incident["id"]
    category = incident["category"]
    sensitive = incident["is_sensitive_conflict"]
    title = email_title(category, sensitive)
    building = incident["building"]
    room = incident["room"]
    location = []
    if not sensitive:
        if building in KNOWN_BUILDINGS:
            location.append(building)
        if room and (re.fullmatch(r"[0-9]{1,2}-[0-9]{2,3}[а-яa-z]?", room, re.IGNORECASE) or re.fullmatch(r"[0-9]{2,4}[а-яa-z]?", room, re.IGNORECASE) or room in {"лифт", "коридор 3 этаж"}):
            location.append(f"помещение {room}")

    department = (incident["recommended_department_name"] or "").strip() or "Подразделение, указанное в карточке проблемы"
    if sensitive:
        action = "Организовать независимую проверку с соблюдением конфиденциальности."
    elif incident["is_safety_critical"]:
        action = "Немедленно организовать проверку силами дежурной службы."
    else:
        action = "Проверить информацию и зафиксировать результат в карточке проблемы."

    subject = f"[ЧГУ · UniPulse] Проблема #{incident_id} — {title}"
    body = "\n".join([
        "Чеченский государственный университет им. А. А. Кадырова",
        "Служебное уведомление UniPulse",
        "",
        f"Проблема #{incident_id}: {title}",
        f"Приоритет: {PRIORITY_LABELS[incident['priority']]}",
        f"Категория: {category}",
        f"Место: {', '.join(location) or 'не указано в уведомлении'}",
        f"Связанных обращений: {incident['appeal_count']}",
        f"Рекомендуемое подразделение: {department}",
        f"Рекомендуемое действие: {action}",
        f"Основание уведомления: {TRIGGER_NOTES[trigger]}",
        "",
        f"Карточка проблемы: http://localhost:3000/?incident={incident_id}",
    ])
    return subject, body


def deliver_email(email: OutboxEmailOut) -> tuple[DeliveryStatus, str | None]:
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASS", "")
    if not (user and password and email.recipient):
        return "outbox_demo", None

    try:
        message = EmailMessage()
        message["From"] = os.getenv("SMTP_FROM") or user
        message["To"] = email.recipient
        message["Subject"] = email.subject
        message.set_content(email.body)
        host = os.getenv("SMTP_HOST") or "smtp.gmail.com"
        port = int(os.getenv("SMTP_PORT") or "587")
        smtp = smtplib.SMTP(host, port, timeout=8)
        try:
            try:
                import certifi
                cafile = certifi.where()
            except ImportError:
                cafile = None
            smtp.starttls(context=ssl.create_default_context(cafile=cafile))
            smtp.login(user, password)
            smtp.send_message(message)
        finally:
            with suppress(OSError, smtplib.SMTPException):
                smtp.quit()
    except Exception as error:
        # SMTP replies can contain mailbox addresses and server diagnostics.
        return "failed", f"Ошибка отправки SMTP ({type(error).__name__})."
    return "sent_smtp", None
