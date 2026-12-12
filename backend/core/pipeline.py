"""Stages 2–4: Multi-signal candidate graph, hard anti-merge vetoes, recurrence waves, disputed-link clarify, compact React Flow graph, and v2 benchmark."""

from __future__ import annotations

import csv
import hashlib
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional

from backend.core.campus import TOPIC_REGISTRY
from backend.core.embeddings import compute_similarity_matrix
from backend.core.llm_gateway import (
    classify_unknown_appeal_with_llm,
    enrich_cluster_with_llm,
    get_gateway_config,
)
from backend.core.normalizer import normalize_appeal
from backend.core.privacy import detect_plumbing_emergency
from backend.core.rag import get_kb
from backend.core.validator import normalize_live, validate_appeal
from backend.core.schemas import (
    AppealIn,
    AppealLink,
    AppealPreviewOut,
    BatchAnalysisOut,
    BenchmarkOut,
    ClarificationOut,
    DepartmentIn,
    EvidenceGraph,
    GraphEdge,
    GraphNode,
    IncidentDetail,
    IncidentDraft,
    IncidentSummary,
    LLMMode,
    NormalizedAppeal,
    PriorityLevel,
)

# Room-scoped categories where different explicit rooms MUST NOT merge
ROOM_SCOPED_CATEGORIES = {"ИТ", "Оборудование", "Инфраструктура", "Образовательный процесс", "Безопасность"}

# Causal network link: wifi_net <-> ucomplex_web ONLY when in the same explicit room & close time!
NETWORK_COUPLED_TOPICS = {"wifi_net", "ucomplex_web"}

# Clarification markers for disputed UComplex vs Wi-Fi link
OTHER_SITES_WORKED_MARKERS = (
    "остальные сайты открывались",
    "другие сайты открывались",
    "другие сайты работают",
    "остальные сайты работают",
    "интернет работал",
    "вайфай работал",
    "wi-fi работал",
    "сеть была",
    "только ucomplex",
    "только юкомплекс",
    "остальное грузилось",
)

NO_INTERNET_CONFIRMED_MARKERS = (
    "другие сайты тоже не открывались",
    "остальные сайты не открывались",
    "ничего не грузилось",
    "интернета не было",
    "вайфая не было",
    "сети не было",
    "вообще нет сети",
    "ни один сайт",
)

DEPT_ID_RE = re.compile(r"\b(D\d{2})\b")
URL_SPLIT_RE = re.compile(r"\s*;\s*")


def parse_department_row(row: dict[str, str]) -> DepartmentIn:
    """Universal v2 + legacy department row parser."""
    dept_id = (row.get("department_id") or row.get("id") or "").strip()
    dept_name = (row.get("department_name") or row.get("name") or "").strip()
    responsibilities = (row.get("responsibilities") or row.get("area") or "").strip()
    scope_summary = (row.get("official_scope_summary") or row.get("area") or responsibilities).strip()
    related_units = (row.get("related_units") or "").strip()
    related_ids = [m for m in DEPT_ID_RE.findall(related_units) if m != dept_id]
    raw_url = (row.get("source_url") or "").strip()
    urls = [u.strip() for u in URL_SPLIT_RE.split(raw_url) if u.strip()]
    ver_note = (row.get("verification_note") or "").strip()
    is_cond = ("условн" in dept_name.lower()) or ("условн" in ver_note.lower())

    return DepartmentIn(
        id=dept_id,
        name=dept_name,
        area=scope_summary or responsibilities,
        categories=[c.strip() for c in (row.get("categories") or "").split("|") if c.strip()],
        keywords=[k.strip() for k in (row.get("keywords") or "").split(",") if k.strip()],
        escalation_contact=(row.get("escalation_contact") or "").strip() or None,
        is_demo=str(row.get("is_demo", "false" if row.get("department_id") else "true")).lower() == "true",
        responsibilities=responsibilities,
        official_scope_summary=scope_summary,
        related_units=related_units,
        related_unit_ids=related_ids,
        source_url=urls[0] if urls else raw_url,
        source_urls=urls,
        verification_note=ver_note,
        verified_at=(row.get("verified_at") or "").strip(),
        dataset_note=(row.get("dataset_note") or "").strip(),
        is_conditional_route=is_cond,
    )


def parse_appeal_row(row: dict[str, str]) -> AppealIn:
    """Universal v2 + legacy appeal row parser."""
    ext_id = (row.get("appeal_id") or row.get("external_id") or row.get("id") or "").strip()
    ts = (row.get("created_at") or row.get("timestamp") or row.get("datetime") or row.get("date") or "").strip()
    text = (row.get("text") or row.get("message") or row.get("appeal_text") or "").strip()
    building = (row.get("building") or row.get("location") or row.get("корпус") or "").strip() or None
    room = (row.get("room") or row.get("аудитория") or "").strip() or None
    author_role = (row.get("author_role") or "student").strip() or "student"
    channel = (row.get("channel") or row.get("source") or "csv").strip() or "csv"
    data_origin = (row.get("data_origin") or "csv_import").strip() or "csv_import"
    raw_anon = str(row.get("is_anonymous") or "").strip().lower()
    is_anon = raw_anon in {"1", "true", "yes", "да"}

    return AppealIn(
        external_id=ext_id,
        timestamp=ts,
        text=text,
        building=building,
        room=room,
        source=row.get("source") or channel,
        is_anonymous=is_anon,
        author_role=author_role,
        channel=channel,
        data_origin=data_origin,
    )


def _are_buildings_conflicting(a: NormalizedAppeal, b: NormalizedAppeal) -> bool:
    return bool(a.building and b.building and a.building != b.building)


def _are_rooms_conflicting(a: NormalizedAppeal, b: NormalizedAppeal) -> bool:
    if a.category not in ROOM_SCOPED_CATEGORIES and b.category not in ROOM_SCOPED_CATEGORIES:
        return False
    return bool(a.room and b.room and a.room != b.room)


def _are_floors_conflicting(a: NormalizedAppeal, b: NormalizedAppeal) -> bool:
    if a.floor is not None and b.floor is not None and a.floor != b.floor and not (a.room and a.room == b.room):
        return True
    return False


def _are_topics_compatible(a: NormalizedAppeal, b: NormalizedAppeal) -> bool:
    if a.topic == b.topic:
        # Never auto-merge two generic "general" singletons unless high lexical overlap
        return True
    # Classic Case #002 / UP-0301 / UP-0313: Wi-Fi outage + "не открывается UComplex" in the SAME room!
    if {a.topic, b.topic} == NETWORK_COUPLED_TOPICS:
        if a.room and b.room and a.room == b.room:
            return True
        # Implicit "в этой аудитории" with room missing on one side would require explicit room on the other,
        # NOT university-wide UComplex login/FAQ!
        return False
    return False


def _has_hard_veto(a: NormalizedAppeal, b: NormalizedAppeal) -> bool:
    """Hard anti-merge vetoes to prevent false merges."""
    # Separate pure FAQ and pure Suggestions from active incidents/delays
    if (a.intent_type == "faq") != (b.intent_type == "faq"):
        return True
    if (a.intent_type == "suggestion") != (b.intent_type == "suggestion"):
        return True

    if a.is_safety_critical != b.is_safety_critical:
        return True
    if a.is_safety_critical and b.is_safety_critical:
        # Safety signals merge ONLY if same room (e.g. 11 reports of broken socket in 3-29 on Dec 9)
        if not (a.room and b.room and a.room == b.room and not _are_buildings_conflicting(a, b)):
            return True

    if a.is_sensitive_conflict != b.is_sensitive_conflict:
        return True
    if a.is_sensitive_conflict and b.is_sensitive_conflict:
        return True

    if not _are_topics_compatible(a, b):
        return True

    if _are_buildings_conflicting(a, b):
        return True
    if _are_rooms_conflicting(a, b):
        return True
    if _are_floors_conflicting(a, b):
        return True

    # If one appeal is explicitly in a room (e.g. 3-21 network) and the other is a university-wide UComplex web query without a room
    if {a.topic, b.topic} == NETWORK_COUPLED_TOPICS and (not a.room or not b.room):
        return True

    # Episode time window veto:
    # Different calendar days OR > 12 hours apart -> separate wave/episode (linked via recurrence detector instead!)
    if a.calendar_day and b.calendar_day and a.calendar_day != b.calendar_day:
        return True
    if a.timestamp_minutes is not None and b.timestamp_minutes is not None:
        if abs(a.timestamp_minutes - b.timestamp_minutes) > 720:
            return True

    return False


def _pair_score(a: NormalizedAppeal, b: NormalizedAppeal, sem_sim: float) -> tuple[float, list[str]]:
    """Compute interpretable multi-signal link score in [0, 1] + human-readable evidence reasons."""
    reasons: list[str] = []

    if a.topic == "general" and b.topic == "general":
        return (round(float(sem_sim), 3), ["лексическое сходство"]) if sem_sim >= 0.72 else (0.0, [])

    loc_score = 0.0
    if a.room and b.room and a.room == b.room:
        loc_score = 1.0
        reasons.append(f"одна аудитория ({a.room})")
    elif a.building and b.building and a.building == b.building:
        loc_score = 0.75
        reasons.append(f"один объект ({a.building.split(',')[0]})")
    elif not a.room and not b.room:
        # Non-room-scoped university topic (stipends, certificates, EBS Lan, conferences, UComplex auth)
        loc_score = 0.65

    time_score = 0.0
    if a.timestamp_minutes is not None and b.timestamp_minutes is not None:
        dt = abs(a.timestamp_minutes - b.timestamp_minutes)
        if dt <= 45:
            time_score = 1.0
            reasons.append(f"близкое время ({dt} мин)")
        elif dt <= 180:
            time_score = 0.85
            reasons.append(f"интервал {round(dt / 60, 1)} ч")
        elif dt <= 600:
            time_score = 0.70
            reasons.append("в течение одного дня")
    elif a.class_period and b.class_period and a.class_period == b.class_period:
        time_score = 0.9
        reasons.append(f"одна пара ({a.class_period}-я)")

    is_net_coupled = {a.topic, b.topic} == NETWORK_COUPLED_TOPICS and bool(a.room and a.room == b.room)
    if a.topic == b.topic:
        srv_score = 1.0
        reasons.append("общая тема/сервис")
    elif is_net_coupled:
        srv_score = 0.92
        reasons.append("возможная сетевая связь (Wi-Fi ↔ UComplex)")
    else:
        srv_score = 0.0

    # Guard against merging two unrelated single-PC minor faults in different rooms when room is missing
    if a.category in {"Оборудование", "Инфраструктура"} and not (a.room and b.room and a.room == b.room):
        if not (a.building and b.building and a.building == b.building and a.topic in {"dorm_water", "dorm_lighting", "roof_leak", "restroom_water"}):
            # Missing room on one side (e.g. "Интернет в этой аудитории опять недоступен" or "В первом корпусе снова капает")
            if (a.room and not b.room) or (b.room and not a.room):
                score = 0.45 * sem_sim + 0.25 * time_score + 0.35 * srv_score
                return round(min(1.0, float(score)), 3), reasons
            return round(float(0.55 * sem_sim + 0.20 * loc_score + 0.25 * time_score), 3), reasons

    score = 0.20 * sem_sim + 0.30 * loc_score + 0.20 * time_score + 0.35 * srv_score
    return round(min(1.0, float(score)), 3), reasons


def route_topic_to_department(
    topic: str,
    is_safety: bool,
    is_conflict: bool,
    combined_text: str,
    departments: list[DepartmentIn],
    *,
    suggested_department_id: Optional[str] = None,
) -> tuple[DepartmentIn, list[str]]:
    """Route cluster to official ChSU D01–D14 (with automatic fallback to legacy department IDs)."""
    by_id = {d.id: d for d in departments}

    if is_safety:
        topic = "safety_elec"
    elif is_conflict:
        topic = "conflict_ethics"
    _, v2_primary, legacy_primary, co_ids = TOPIC_REGISTRY.get(topic, TOPIC_REGISTRY["general"])
    if (
        topic == "general"
        and suggested_department_id in by_id
        and (DEPT_ID_RE.fullmatch(suggested_department_id) or v2_primary not in by_id)
        and suggested_department_id not in {"ethics_control", "safety_security"}
    ):
        dept = by_id[suggested_department_id]
        return dept, [cid for cid in dept.related_unit_ids if cid in by_id and cid != dept.id]

    if v2_primary in by_id:
        dept = by_id[v2_primary]
        valid_co = [cid for cid in (list(co_ids) + dept.related_unit_ids) if cid in by_id and cid != dept.id]
        dedup_co = list(dict.fromkeys(valid_co))
        return dept, dedup_co

    if legacy_primary in by_id:
        return by_id[legacy_primary], []

    # Fallback lexical match over responsibilities + scope + keywords
    best_dept = departments[0] if departments else DepartmentIn(id="D01", name="Управление информатизации", area="ИТ")
    best_hits = -1
    low = combined_text.lower()
    for d in departments:
        if d.id == "ethics_control" and not is_conflict:
            continue
        haystack = f"{d.responsibilities} {d.official_scope_summary} {' '.join(d.keywords)}".lower()
        tokens = [t for t in re.findall(r"[а-яёa-z]{4,}", haystack)]
        hits = sum(1 for kw in d.keywords if kw and kw.lower() in low) * 3
        hits += sum(1 for tok in set(tokens) if tok[:5] in low)
        if hits > best_hits:
            best_hits = hits
            best_dept = d
    return best_dept, [cid for cid in best_dept.related_unit_ids if cid in by_id]


def _classify_unknown_appeal(
    norm: NormalizedAppeal, departments: list[DepartmentIn]
) -> tuple[NormalizedAppeal, Optional[str]]:
    prediction = classify_unknown_appeal_with_llm(norm.redacted_text, departments)
    if prediction is None:
        return norm, None

    is_safety = prediction["is_safety_critical"]
    topic = "safety_elec" if is_safety else prediction["topic"]
    is_conflict = topic == "conflict_ethics"
    category = TOPIC_REGISTRY[topic][0]
    missing_fields = [field for field in norm.missing_fields if field != "room"]
    if not norm.room and category in {"ИТ", "Оборудование", "Инфраструктура", "Безопасность"}:
        missing_fields.append("room")
    return norm.model_copy(update={
        "topic": topic,
        "category": category,
        "intent_type": "incident" if is_safety or is_conflict else prediction["intent_type"],
        "is_safety_critical": is_safety,
        "is_sensitive_conflict": is_conflict,
        "service_tags": [topic] if topic != "general" else [],
        "missing_fields": missing_fields,
    }), prediction["department_id"]


def preview_appeal(appeal: AppealIn, departments: list[DepartmentIn], *, use_llm: bool = True) -> AppealPreviewOut:
    """Stateless preview with a bounded provider call for unknown topics."""
    validation = validate_appeal(appeal, use_llm=False)
    norm = normalize_live(appeal)
    suggested_department_id = None
    if (use_llm and validation.validation_decision == "valid" and not validation.reason_code
            and norm.topic == "general" and get_gateway_config().active_mode() != "local_fallback"):
        norm, suggested_department_id = _classify_unknown_appeal(norm, departments)
    dept, _ = route_topic_to_department(
        norm.topic, norm.is_safety_critical, norm.is_sensitive_conflict, norm.clean_core_text, departments,
        suggested_department_id=suggested_department_id,
    )
    rag_sources = get_kb().search(norm.clean_core_text, category=norm.category, top_k=2)
    return AppealPreviewOut(
        **validation.model_dump(),
        clean_text=norm.clean_core_text,
        category=norm.category,
        topic=norm.topic,
        intent_type=norm.intent_type,
        building=norm.building,
        room=norm.room,
        is_safety_critical=norm.is_safety_critical,
        recommended_department_id=dept.id,
        recommended_department_name=dept.name,
        rag_sources=rag_sources,
    )


def _compute_priority(members: list[NormalizedAppeal], is_recurring: bool = False) -> PriorityLevel:
    if any(m.is_safety_critical for m in members):
        return "critical"
    if any(m.is_sensitive_conflict for m in members):
        return "high"
    intents = Counter(m.intent_type for m in members)
    dominant_intent = intents.most_common(1)[0][0]
    count = len(members)
    if dominant_intent in {"faq", "suggestion"}:
        return "medium" if count >= 8 else "low"
    if count >= 12 or (is_recurring and count >= 5):
        return "critical"
    if count >= 4 or is_recurring:
        return "high"
    if dominant_intent == "process_delay" or count >= 2:
        return "medium"
    return "low"


def _format_time_window(members: list[NormalizedAppeal]) -> str:
    mins = [m.timestamp_minutes for m in members if m.timestamp_minutes is not None]
    day = next((m.calendar_day for m in members if m.calendar_day), None)
    day_short = f"{day[8:10]}.{day[5:7]}" if day and len(day) == 10 else ""
    if len(members) == 1:
        return members[0].timestamp or "время не указано"
    if not mins:
        return f"{len(members)} обращений"
    span = max(mins) - min(mins)
    prefix = f"{day_short} · " if day_short else ""
    if span == 0:
        return f"{prefix}{len(members)} обр. одновременно"
    if span < 60:
        return f"{prefix}{len(members)} обр. за {span} мин"
    hours = round(span / 60, 1)
    return f"{prefix}{len(members)} обр. за {hours} ч"


def _detect_disputed_link(
    member: NormalizedAppeal,
    members: list[NormalizedAppeal],
) -> tuple[bool, Optional[str], Optional[str]]:
    """Flag partial-evidence links (e.g. UComplex down in Room 3-21 / 305 without confirming other sites)."""
    if len(members) < 2:
        return False, None, None

    cluster_topics = {m.topic for m in members}

    # Case 1: Mentions UComplex only, grouped with Wi-Fi outage in the same room (#002 / UP-0301 / UP-0313)
    if member.topic == "ucomplex_web" and "wifi_net" in cluster_topics:
        loc = f"ауд. {member.room}" if member.room else "аудитории"
        return (
            True,
            f"Совпали {loc} и время, но из сообщения неизвестно, работали ли другие сайты.",
            f"В {loc} не открывался только UComplex или другие сайты тоже не работали?",
        )

    # Case 2: Implicit location ("в этой аудитории") merged into an explicit room cluster
    cluster_rooms = {m.room for m in members if m.room}
    if not member.room and len(cluster_rooms) == 1 and "этой аудитории" in member.raw_text.lower():
        room = next(iter(cluster_rooms))
        return (
            True,
            f"Схожая тема и время, но аудитория указана косвенно («в этой аудитории», группа относится к ауд. {room}).",
            f"Уточните, пожалуйста, проблема наблюдалась именно в аудитории {room}?",
        )

    return False, None, None


TOPIC_TITLES: dict[str, str] = {
    "wifi_net": "Сбой сети и доступа в интернет",
    "ucomplex_auth": "Сбой авторизации в личном кабинете UComplex",
    "ucomplex_web": "Недоступность сервиса UComplex",
    "ucomplex_materials": "Ошибка открытия учебных материалов в UComplex",
    "lab_ide": "Сбой запуска среды разработки (IDE)",
    "projector": "Неисправность проектора / вывода презентации",
    "pc_hw": "Неисправность компьютерного оборудования",
    "printer": "Неисправность принтера",
    "audio": "Неисправность аудиооборудования",
    "schedule_conflict": "Накладка в учебном расписании",
    "room_move": "Несоответствие аудитории после переноса занятия",
    "exam_conflict": "Пересечение времени зачётов в расписании",
    "course_materials_missing": "Отсутствие методических материалов дисциплины",
    "certificate_study": "Задержка выдачи справок об обучении (> 5 раб. дней)",
    "certificate_grades": "Задержка и расхождение по готовности справок об успеваемости",
    "transfer_docs": "Расхождение требований к документам на перевод",
    "academic_leave": "Запросы о порядке оформления академического отпуска",
    "stipend_payout": "Задержка перечисления стипендии",
    "financial_aid": "Запросы о сроках и порядке материальной помощи",
    "dorm_water": "Перебои с горячей водой",
    "dorm_lighting": "Неисправность освещения коридора",
    "dorm_repair": "Бытовая неисправность в общежитии",
    "heating": "Недостаточное отопление (холодные радиаторы)",
    "lighting": "Неисправность освещения",
    "window_door": "Неисправность оконной / дверной фурнитуры",
    "furniture": "Повреждение учебной мебели",
    "roof_leak": "Протечка потолка в коридоре",
    "restroom_water": "Отсутствие воды в санузле",
    "campus_maint": "Заявка на содержание территории / входной группы",
    "ebs_lan_error": "Ошибка доступа к учебному пособию в ЭБС «Лань»",
    "ebs_lan_remote": "Вопросы удалённого доступа к ЭБС «Лань» из дома",
    "library_return": "Не отражён возврат сданных книг в учётной системе",
    "library_catalog": "Замечание по работе каталога / оборудования библиотеки",
    "canteen_queue": "Большая очередь и ожидание на кассе столовой",
    "canteen_terminal": "Сбой оплаты картой на терминале пищеблока",
    "canteen_other": "Обращение по работе объекта питания",
    "conf_reg_error": "Ошибка электронной регистрации на научную конференцию",
    "conf_thesis_dates": "Расхождение дат приёма тезисов научного конкурса",
    "seminar_confirm": "Отсутствие подтверждений регистрации на научный семинар",
    "science_other": "Обращение по научному мероприятию",
    "suggest_study_space": "Инициатива: расширение мест для самостоятельной работы",
    "suggest_charging": "Инициатива: точки зарядки ноутбуков и телефонов в холле",
    "suggest_calendar": "Инициатива: единый календарь мероприятий и конкурсов ЧГУ",
    "suggest_projects": "Инициатива: каталог студенческих проектных команд",
    "suggest_digital": "Инициатива: уведомления о дедлайнах в UComplex",
    "suggest_campus": "Предложение по благоустройству кампуса",
}


def _default_cluster_copy(
    members: list[NormalizedAppeal],
    topic: str,
    dominant_intent: str,
    dept: DepartmentIn,
    building: Optional[str],
    room: Optional[str],
    recurrence_label: Optional[str] = None,
) -> tuple[str, str, str]:
    short_bldg = building.split(",")[0] if building else ""
    loc_suffix = f" в ауд. {room}" if room else (f" ({short_bldg})" if short_bldg else "")
    rec_prefix = "↻ Повтор: " if recurrence_label else ""

    if any(m.is_safety_critical for m in members):
        if any(detect_plumbing_emergency(m.redacted_text) for m in members):
            title = f"КРИТИЧНО: авария водоснабжения{loc_suffix}"
            summary = f"Зафиксировано сообщение об аварии{loc_suffix}. Требуются ограждение и проверка."
            action = f"НЕМЕДЛЕННО передать в {dept.name} и вызвать аварийную службу{loc_suffix}."
            return title, summary, action
        title = f"КРИТИЧНО: угроза электробезопасности{loc_suffix}"
        summary = (
            f"Зафиксировано {len(members)} сообщ. об опасном повреждении электрооборудования{loc_suffix} "
            f"(«{members[0].clean_core_text}»). Требуется немедленное ограждение и проверка."
        )
        action = f"НЕМЕДЛЕННО направить дежурного электрика и {dept.name}: обесточить/оградить точку{loc_suffix}."
        return title, summary, action

    if any(m.is_sensitive_conflict for m in members):
        title = "Конфиденциальное обращение: проверка этики / конфликта интересов"
        summary = "Чувствительная жалоба на сотрудника/подразделение. Автоматическая пересылка заблокирована."
        action = "Передать на независимую проверку руководству с защитой персональных данных заявителя."
        return title, summary, action

    if len(members) == 1 and dominant_intent not in {"suggestion", "faq"} and topic not in {"wifi_net"}:
        short = members[0].clean_core_text.strip().rstrip(".")
        title = short[:76] + ("…" if len(short) > 76 else "")
        summary = f"Одиночное обращение ({members[0].category}{loc_suffix}): {members[0].redacted_text}"
        action = f"Передать на плановую проверку в {dept.name}."
        return title, summary, action

    base_title = TOPIC_TITLES.get(topic)
    if not base_title:
        short = members[0].clean_core_text.strip().rstrip(".")
        base_title = short[:68] + ("…" if len(short) > 68 else "")

    title = f"{rec_prefix}{base_title}{loc_suffix}"
    cond_note = " Маршрут условный — требуется уточнить ответственного за объект." if dept.is_conditional_route else ""

    if dominant_intent == "faq":
        summary = (
            f"Сгруппировано {len(members)} однотипных справочных запросов ({base_title.lower()}). "
            f"Рекомендуется закрыть автоответом из базы знаний ЧГУ и проверить полноту инструкции на сайте."
        )
        action = f"Показать карточку самопомощи из БЗ ЧГУ; уведомить {dept.name} о частых вопросах.{cond_note}"
    elif dominant_intent == "suggestion":
        summary = f"Консолидирована студенческая инициатива ({len(members)} обращений){loc_suffix}: «{members[0].clean_core_text}»."
        action = f"Передать инициативу на рассмотрение в {dept.name}.{cond_note}"
    elif dominant_intent == "process_delay":
        summary = f"Выявлено {len(members)} независимых обращений о нарушении регламентных сроков{loc_suffix}."
        action = f"Передать в {dept.name}: сверить реестр заявок и опубликовать статус готовности.{cond_note}"
    else:
        rec_note = f" Выявлен рецидив ({recurrence_label})." if recurrence_label else " Связь является гипотезой до проверки."
        if len(members) == 1:
            summary = f"Одиночное обращение{loc_suffix}: {members[0].redacted_text}"
        else:
            summary = f"Объединено {len(members)} обращений{loc_suffix}.{rec_note}"
        action = f"Передать на проверку в {dept.name}{loc_suffix}.{cond_note}"

    return title, summary, action


def build_evidence_graph(
    incident_title: str,
    category: str,
    building: Optional[str],
    room: Optional[str],
    dept_name: str,
    is_critical: bool,
    appeals_with_links: list[dict[str, Any]],
    recurrence_label: Optional[str] = None,
    co_departments: Optional[list[str]] = None,
    is_conditional_route: bool = False,
) -> EvidenceGraph:
    """Build compact, readable React Flow graph even for 15–30 appeal clusters!

    Shows all disputed appeals + representative appeals up to MAX_VISIBLE_APPEALS (6),
    and collapses any remaining appeals into an interactive summary node `+ ещё K обращений`.
    """
    nodes: list[GraphNode] = []
    edges: list[GraphEdge] = []

    inc_node_id = "incident_hub"
    dept_node_id = "dept_target"
    loc_label = f"Ауд. {room}" if room else (building.split(",")[0] if building else category)
    loc_node_id = "context_hub"

    MAX_VISIBLE = 6
    total = len(appeals_with_links)
    if total > MAX_VISIBLE + 1:
        disputed_items = [it for it in appeals_with_links if it.get("is_disputed")]
        regular_items = [it for it in appeals_with_links if not it.get("is_disputed")]
        keep_disputed = disputed_items[:3]
        keep_regular = regular_items[: max(1, MAX_VISIBLE - len(keep_disputed))]
        visible_items = keep_regular + keep_disputed
        visible_ids = {str(it.get("external_id")) for it in visible_items}
        hidden_items = [it for it in appeals_with_links if str(it.get("external_id")) not in visible_ids]
    else:
        visible_items = appeals_with_links
        hidden_items = []

    # Column 1: Representative + Disputed Appeals
    for idx, item in enumerate(visible_items):
        ext_id = str(item.get("external_id", f"#{idx + 1}"))
        txt = str(item.get("redacted_text") or item.get("text") or "")
        short = txt[:44] + ("…" if len(txt) > 44 else "")
        is_disp = bool(item.get("is_disputed", False))
        nid = f"appeal_{ext_id}"
        nodes.append(
            GraphNode(
                id=nid,
                type="appeal",
                label=f"{ext_id}: {short}",
                subtitle=item.get("timestamp") or "",
                is_disputed=is_disp,
                is_critical=is_critical,
                position={"x": 20.0, "y": float(idx * 104)},
            )
        )
        edge_label = "Спорная связь (!)" if is_disp else str(item.get("link_reason") or "смысловая связь")[:34]
        edges.append(
            GraphEdge(
                id=f"e_{nid}_{loc_node_id}",
                source=nid,
                target=loc_node_id,
                label=edge_label,
                is_disputed=is_disp,
                animated=is_disp or is_critical,
            )
        )

    row_count = len(visible_items)
    if hidden_items:
        cluster_nid = "appeal_overflow_cluster"
        hidden_ids = [str(it.get("external_id", "")) for it in hidden_items]
        nodes.append(
            GraphNode(
                id=cluster_nid,
                type="appeal_cluster",
                label=f"+ ещё {len(hidden_items)} однотипных обращений",
                subtitle=", ".join(hidden_ids[:4]) + ("…" if len(hidden_ids) > 4 else ""),
                hidden_count=len(hidden_items),
                hidden_appeal_ids=hidden_ids,
                position={"x": 20.0, "y": float(row_count * 104)},
            )
        )
        edges.append(
            GraphEdge(
                id=f"e_{cluster_nid}_{loc_node_id}",
                source=cluster_nid,
                target=loc_node_id,
                label=f"группа ({len(hidden_items)} обр.)",
            )
        )
        row_count += 1

    mid_y = max(0.0, (row_count - 1) * 52.0)

    # Column 2: Shared Context Hub
    nodes.append(
        GraphNode(
            id=loc_node_id,
            type="location" if (room or building) else "service",
            label=loc_label,
            subtitle=building if (room and building) else category,
            position={"x": 360.0, "y": mid_y},
        )
    )

    # Column 3: Incident Hypothesis (+ optional Recurrence badge node above)
    nodes.append(
        GraphNode(
            id=inc_node_id,
            type="incident",
            label=incident_title,
            subtitle="Гипотеза (требует проверки)" if not is_critical else "CRITICAL — немедленная проверка",
            is_critical=is_critical,
            position={"x": 640.0, "y": mid_y},
        )
    )
    edges.append(
        GraphEdge(
            id=f"e_{loc_node_id}_{inc_node_id}",
            source=loc_node_id,
            target=inc_node_id,
            label=f"{total} обр.",
            animated=is_critical,
        )
    )

    if recurrence_label:
        rec_id = "recurrence_wave"
        nodes.append(
            GraphNode(
                id=rec_id,
                type="recurrence",
                label=f"↻ Рецидив проблемы",
                subtitle=recurrence_label,
                position={"x": 640.0, "y": max(0.0, mid_y - 135.0)},
            )
        )
        edges.append(
            GraphEdge(
                id=f"e_{rec_id}_{inc_node_id}",
                source=rec_id,
                target=inc_node_id,
                label="повторная волна",
                animated=True,
            )
        )

    # Column 4: Recommended Department (+ Co-executors note)
    dept_sub = "⚠ Условный маршрут (уточнить)" if is_conditional_route else "Ответственное подразделение"
    if co_departments:
        dept_sub = f"{dept_sub} · Соисп.: {', '.join(co_departments[:2])}"
    nodes.append(
        GraphNode(
            id=dept_node_id,
            type="department",
            label=dept_name,
            subtitle=dept_sub,
            is_disputed=is_conditional_route,
            position={"x": 960.0, "y": mid_y},
        )
    )
    edges.append(
        GraphEdge(
            id=f"e_{inc_node_id}_{dept_node_id}",
            source=inc_node_id,
            target=dept_node_id,
            label="условный маршрут" if is_conditional_route else "маршрут",
            is_disputed=is_conditional_route,
        )
    )

    return EvidenceGraph(nodes=nodes, edges=edges)


def analyze_batch(
    appeals: list[AppealIn],
    departments: list[DepartmentIn],
    existing: Optional[list[IncidentSummary]] = None,
    use_llm: bool = True,
) -> BatchAnalysisOut:
    """Stateless 4-stage hybrid analysis: Privacy+Normalizer -> Local Graph -> Recurrence+RAG -> Drafts."""
    t0 = time.perf_counter()
    normalized = [normalize_live(a) if a.data_origin == "live_intake" else normalize_appeal(a) for a in appeals]
    n = len(normalized)
    pii_count = sum(1 for a in normalized if a.pii_detected)
    active_mode = get_gateway_config().active_mode()
    used_mode: LLMMode = "local_fallback"
    route_suggestions: dict[int, str] = {}
    if use_llm and active_mode != "local_fallback" and departments:
        unknown = [i for i, norm in enumerate(normalized) if norm.topic == "general"]
        for i in unknown[:8]:
            normalized[i], suggested_id = _classify_unknown_appeal(normalized[i], departments)
            if suggested_id is not None:
                used_mode = active_mode
                if normalized[i].topic == "general":
                    route_suggestions[i] = suggested_id

    if n == 0:
        return BatchAnalysisOut(
            normalized_appeals=[],
            incidents=[],
            llm_mode=used_mode,
            pii_redacted_count=0,
            elapsed_ms=0,
        )

    # Vectorize clean core text (stripped of polite boilerplate) so shared suffixes don't pollute cosine similarity!
    texts = [a.clean_core_text or a.redacted_text for a in normalized]
    sim_mat = compute_similarity_matrix(texts)

    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: int, y: int) -> None:
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    best_edge: dict[int, tuple[float, list[str]]] = {}
    MERGE_THRESHOLD = 0.56

    for i in range(n):
        for j in range(i + 1, n):
            if _has_hard_veto(normalized[i], normalized[j]):
                continue
            score, reasons = _pair_score(normalized[i], normalized[j], float(sim_mat[i, j]))
            if score >= MERGE_THRESHOLD:
                union(i, j)
                if score > best_edge.get(i, (0.0, []))[0]:
                    best_edge[i] = (score, reasons)
                if score > best_edge.get(j, (0.0, []))[0]:
                    best_edge[j] = (score, reasons)

    # Second pass: attach implicit-location ("в этой аудитории" / missing building on same day & same topic)
    # when unambiguous single room/building cluster exists on the same calendar day
    groups_first: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        groups_first[find(i)].append(i)

    for i in range(n):
        if len(groups_first[find(i)]) > 1:
            continue
        ai = normalized[i]
        if ai.topic == "general" or ai.is_safety_critical or ai.is_sensitive_conflict:
            continue
        # Look for a multi-appeal group on the exact same calendar_day and exact same topic with compatible room/building
        candidates: list[int] = []
        for root_id, idxs in groups_first.items():
            if root_id == find(i) or len(idxs) < 2:
                continue
            rep = normalized[idxs[0]]
            if rep.calendar_day != ai.calendar_day or rep.topic != ai.topic:
                continue
            if (rep.intent_type == "faq") != (ai.intent_type == "faq"):
                continue
            if (rep.intent_type == "suggestion") != (ai.intent_type == "suggestion"):
                continue
            if _are_buildings_conflicting(ai, rep) or _are_rooms_conflicting(ai, rep) or _are_floors_conflicting(ai, rep):
                continue
            # If rep has a room and ai doesn't, only attach if ai references "этой аудитории" or has high lexical similarity
            group_rooms = {normalized[k].room for k in idxs if normalized[k].room}
            if group_rooms and not ai.room:
                max_sim = max(float(sim_mat[i, k]) for k in idxs)
                if "этой аудитории" not in ai.raw_text.lower() and max_sim < 0.35:
                    continue
            candidates.append(idxs[0])
        if len(candidates) == 1:
            target = candidates[0]
            union(target, i)
            best_edge[i] = (0.68, ["общая тема и день волны"])

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        groups[find(i)].append(i)

    # Build preliminary cluster metadata in chronological order to detect multi-day recurring waves (e.g. 3-21 02.12 -> 08.12)
    cluster_records: list[dict[str, Any]] = []
    for idxs in groups.values():
        members = [normalized[k] for k in idxs]
        buildings = [m.building for m in members if m.building]
        rooms = [m.room for m in members if m.room]
        building = Counter(buildings).most_common(1)[0][0] if buildings else None
        room = Counter(rooms).most_common(1)[0][0] if rooms else None
        # Dominant topic (prefer wifi_net over ucomplex_web in mixed room network cluster)
        topics = [m.topic for m in members]
        topic = "wifi_net" if ("wifi_net" in topics and "ucomplex_web" in topics) else Counter(topics).most_common(1)[0][0]
        dominant_intent = Counter(m.intent_type for m in members).most_common(1)[0][0]
        min_ts = min((m.timestamp_minutes for m in members if m.timestamp_minutes is not None), default=0)
        day = next((m.calendar_day for m in members if m.calendar_day), None)
        key_raw = f"{members[0].category}|{dominant_intent}|{building or ''}|{room or ''}|{','.join(sorted(m.external_id for m in members))}"
        cluster_key = "inc_" + hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:12]
        cluster_records.append({
            "idxs": idxs,
            "members": members,
            "building": building,
            "room": room,
            "topic": topic,
            "dominant_intent": dominant_intent,
            "min_ts": min_ts,
            "day": day,
            "cluster_key": cluster_key,
        })

    # Detect recurring waves across different days for the same (topic, building, room) on real multi-appeal incidents
    cluster_records.sort(key=lambda r: r["min_ts"])
    seen_waves: dict[tuple[str, str, str], dict[str, Any]] = {}
    for rec in cluster_records:
        rec["recurrence_of"] = None
        rec["recurrence_label"] = None
        if rec["dominant_intent"] in {"faq", "suggestion"}:
            continue
        if len(rec["members"]) < 2 and not any(m.is_safety_critical for m in rec["members"]):
            continue
        # Scope recurrence strictly to localized or specific process waves
        wave_sig = (rec["topic"], rec["building"] or "", rec["room"] or "")
        prev = seen_waves.get(wave_sig)
        if prev and prev["day"] and rec["day"] and prev["day"] != rec["day"]:
            prev_day_fmt = f"{prev['day'][8:10]}.{prev['day'][5:7]}"
            rec["recurrence_of"] = prev["cluster_key"]
            rec["recurrence_label"] = f"Повтор инцидента от {prev_day_fmt} ({len(prev['members'])} обр.)"
        seen_waves[wave_sig] = rec

    # Sort groups by safety critical -> size DESC for staff queue & LLM enrichment priority
    cluster_records.sort(
        key=lambda r: (
            any(m.is_safety_critical for m in r["members"]),
            len(r["members"]),
        ),
        reverse=True,
    )

    kb = get_kb()
    incidents: list[IncidentDraft] = []
    llm_enrichment_budget = 8

    for rec in cluster_records:
        idxs = rec["idxs"]
        members = rec["members"]
        building = rec["building"]
        room = rec["room"]
        topic = rec["topic"]
        dominant_intent = rec["dominant_intent"]
        cluster_key = rec["cluster_key"]
        recurrence_label = rec["recurrence_label"]

        is_safety = any(m.is_safety_critical for m in members)
        is_conflict = any(m.is_sensitive_conflict for m in members)
        combined_text = " ".join(m.clean_core_text for m in members[:8])
        suggestions = Counter(route_suggestions[i] for i in idxs if i in route_suggestions)
        dept, co_ids = route_topic_to_department(
            topic, is_safety, is_conflict, combined_text, departments,
            suggested_department_id=suggestions.most_common(1)[0][0] if suggestions else None,
        )
        priority = _compute_priority(members, is_recurring=bool(recurrence_label))
        category = "Безопасность" if is_safety else ("Конфликт интересов" if is_conflict else TOPIC_REGISTRY.get(topic, TOPIC_REGISTRY["general"])[0])

        title, summary, action = _default_cluster_copy(
            members, topic, dominant_intent, dept, building, room, recurrence_label=recurrence_label
        )

        if use_llm and llm_enrichment_budget > 0 and (len(members) >= 2 or is_safety):
            title, summary, action, mode = enrich_cluster_with_llm(
                [m.redacted_text for m in members[:10]],
                title,
                summary,
                action,
                dept.name,
            )
            if mode != "local_fallback":
                used_mode = mode
            llm_enrichment_budget -= 1

        links: list[AppealLink] = []
        disputed_any = False
        avg_scores: list[float] = []
        all_reasons: set[str] = set()

        for k, m in zip(idxs, members):
            score, reasons = best_edge.get(k, (1.0 if len(members) == 1 else 0.72, ["одиночное обращение"]))
            avg_scores.append(score)
            all_reasons.update(reasons)
            is_disp, disp_reason, clar_q = _detect_disputed_link(m, members)
            if is_disp:
                disputed_any = True
            links.append(
                AppealLink(
                    external_id=m.external_id,
                    link_reason=", ".join(reasons) if len(members) > 1 else "самостоятельное обращение",
                    similarity_score=round(score, 3),
                    is_disputed=is_disp,
                    disputed_reason=disp_reason,
                    clarification_question=clar_q,
                )
            )

        confidence = round(sum(avg_scores) / max(1, len(avg_scores)), 2)
        if disputed_any:
            confidence = min(confidence, 0.78)
        needs_review = (
            any(appeals[i].needs_review for i in idxs) or disputed_any or is_conflict
            or is_safety or dept.is_conditional_route or confidence < 0.75
        )

        if len(members) > 1:
            rationale = (
                f"Объединено {len(members)} обращений ({', '.join(m.external_id for m in members[:6])}"
                f"{'…' if len(members) > 6 else ''}). Основания: {', '.join(sorted(all_reasons))}. "
                + ("Есть спорная связь — рекомендуется уточнение." if disputed_any else "Причина является гипотезой до проверки сотрудником.")
            )
        else:
            rationale = "Самостоятельное обращение: не найдено достаточных оснований для объединения с другими проблемами."

        rag_query = f"{title} {members[0].clean_core_text} {building or ''} {room or ''}"
        rag_sources = kb.search(rag_query, category=category, top_k=2)

        graph_items = [
            {
                "external_id": m.external_id,
                "redacted_text": m.redacted_text,
                "timestamp": m.timestamp,
                "link_reason": lnk.link_reason,
                "is_disputed": lnk.is_disputed,
            }
            for m, lnk in zip(members, links)
        ]
        graph = build_evidence_graph(
            incident_title=title,
            category=category,
            building=building,
            room=room,
            dept_name=f"{dept.id} · {dept.name}" if dept.id.startswith("D") else dept.name,
            is_critical=priority == "critical",
            appeals_with_links=graph_items,
            recurrence_label=recurrence_label,
            co_departments=co_ids,
            is_conditional_route=dept.is_conditional_route,
        )

        incidents.append(
            IncidentDraft(
                cluster_key=cluster_key,
                title=title,
                is_hypothesis=True,
                topic=topic,
                category=category,
                intent_type=dominant_intent,
                priority=priority,
                is_safety_critical=is_safety,
                is_sensitive_conflict=is_conflict,
                confidence=confidence,
                needs_human_review=needs_review,
                building=building,
                room=room,
                time_window_label=_format_time_window(members),
                summary=summary,
                grouping_rationale=rationale,
                recommended_department_id=dept.id,
                recommended_department_name=dept.name,
                related_department_ids=co_ids,
                related_units_note=dept.related_units,
                route_source_url=dept.source_url,
                route_is_conditional=dept.is_conditional_route,
                route_verification_note=dept.verification_note,
                recurrence_of_cluster_key=rec["recurrence_of"],
                recurrence_label=recurrence_label,
                is_recurring_wave=bool(recurrence_label),
                recommended_action=action,
                rag_sources=rag_sources,
                links=links,
                graph=graph,
            )
        )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return BatchAnalysisOut(
        normalized_appeals=normalized,
        incidents=incidents,
        llm_mode=used_mode,
        pii_redacted_count=pii_count,
        elapsed_ms=elapsed_ms,
    )


def reevaluate_clarification(
    appeal: AppealIn,
    clarification_text: str,
    incident: IncidentDetail,
    departments: list[DepartmentIn],
) -> ClarificationOut:
    """Re-evaluate a disputed appeal link (e.g. #002 / UP-0301) after student/staff clarification."""
    low = clarification_text.lower()
    norm = normalize_appeal(
        AppealIn(
            external_id=appeal.external_id,
            timestamp=appeal.timestamp,
            text=f"{appeal.text} Уточнение: {clarification_text}",
            building=appeal.building,
            room=appeal.room,
            source=appeal.source,
            is_anonymous=appeal.is_anonymous,
            author_role=appeal.author_role,
            channel=appeal.channel,
            data_origin=appeal.data_origin,
        )
    )

    # Case 1: Other sites worked -> UComplex-specific issue (D11) -> SPLIT from room Wi-Fi incident (D12)!
    if any(marker in low for marker in OTHER_SITES_WORKED_MARKERS):
        dept, co_ids = route_topic_to_department("ucomplex_web", False, False, norm.clean_core_text, departments)
        loc_str = f" в ауд. {norm.room or incident.room}" if (norm.room or incident.room) else ""
        new_title = f"Локальный сбой доступа к UComplex{loc_str} (при рабочем интернете)"
        new_summary = (
            f"После уточнения по {appeal.external_id} установлено: остальные сайты открывались, "
            f"недоступен именно UComplex. Выделено из сетевого сбоя и направлено в {dept.name}."
        )
        new_action = f"Передать в {dept.name}: проверить доступность сервера UComplex / сессию авторизации."
        new_link = AppealLink(
            external_id=appeal.external_id,
            link_reason="выделено после уточнения (другие сайты работали)",
            similarity_score=1.0,
            is_disputed=False,
        )
        new_graph = build_evidence_graph(
            incident_title=new_title,
            category="ИТ",
            building=norm.building or incident.building,
            room=norm.room or incident.room,
            dept_name=f"{dept.id} · {dept.name}" if dept.id.startswith("D") else dept.name,
            is_critical=False,
            appeals_with_links=[
                {
                    "external_id": appeal.external_id,
                    "redacted_text": norm.redacted_text,
                    "timestamp": appeal.timestamp,
                    "link_reason": new_link.link_reason,
                    "is_disputed": False,
                }
            ],
            co_departments=co_ids,
        )
        new_draft = IncidentDraft(
            cluster_key=f"inc_clarified_{appeal.external_id.lstrip('#')}",
            title=new_title,
            is_hypothesis=True,
            topic="ucomplex_web",
            category="ИТ",
            intent_type="incident",
            priority="medium",
            confidence=0.94,
            needs_human_review=False,
            building=norm.building or incident.building,
            room=norm.room or incident.room,
            time_window_label=appeal.timestamp,
            summary=new_summary,
            grouping_rationale=f"Выделено из «{incident.title}» после уточнения: «{clarification_text}».",
            recommended_department_id=dept.id,
            recommended_department_name=dept.name,
            related_department_ids=co_ids,
            related_units_note=dept.related_units,
            route_source_url=dept.source_url,
            recommended_action=new_action,
            rag_sources=get_kb().search(new_title, category="ИТ", top_k=1),
            links=[new_link],
            graph=new_graph,
        )
        return ClarificationOut(
            action_suggested="split_to_new",
            explanation=(
                f"Уточнение «{clarification_text}» показало, что интернет работал, а не открывался "
                f"только UComplex. Обращение {appeal.external_id} отделено и направлено в {dept.name}."
            ),
            updated_link_reason="отделено: сбой UComplex при рабочем интернете",
            is_disputed=False,
            updated_grouping_rationale=(
                f"После отделения {appeal.external_id} в группе остались подтверждённые сетевые обращения."
            ),
            new_incident_draft=new_draft,
        )

    # Case 2: Confirmed other sites also didn't load -> KEEP & strengthen link!
    if any(marker in low for marker in NO_INTERNET_CONFIRMED_MARKERS):
        return ClarificationOut(
            action_suggested="keep",
            explanation=(
                f"Уточнение «{clarification_text}» подтвердило отсутствие сети в аудитории. "
                f"Спорная связь по {appeal.external_id} снята и подтверждена."
            ),
            updated_link_reason="подтверждено уточнением: другие сайты тоже не работали",
            is_disputed=False,
            updated_grouping_rationale=(
                f"{incident.grouping_rationale} Уточнение по {appeal.external_id} подтвердило общий сбой сети."
            ),
        )

    # Case 3: Clarification gave a different room -> SPLIT!
    if norm.room and incident.room and norm.room != incident.room:
        dept, co_ids = route_topic_to_department(norm.topic, norm.is_safety_critical, norm.is_sensitive_conflict, norm.clean_core_text, departments)
        new_title = f"Отдельное обращение в ауд. {norm.room}"
        new_link = AppealLink(
            external_id=appeal.external_id,
            link_reason=f"другая аудитория ({norm.room})",
            similarity_score=1.0,
            is_disputed=False,
        )
        new_draft = IncidentDraft(
            cluster_key=f"inc_room_{norm.room}_{appeal.external_id.lstrip('#')}",
            title=new_title,
            is_hypothesis=True,
            topic=norm.topic,
            category=norm.category,
            intent_type=norm.intent_type,
            priority="low",
            confidence=0.88,
            needs_human_review=False,
            building=norm.building or incident.building,
            room=norm.room,
            time_window_label=appeal.timestamp,
            summary=f"После уточнения указана аудитория {norm.room}, отличная от ауд. {incident.room}.",
            grouping_rationale=f"Отделено из-за несовпадения аудитории ({norm.room} ≠ {incident.room}).",
            recommended_department_id=dept.id,
            recommended_department_name=dept.name,
            related_department_ids=co_ids,
            recommended_action=f"Передать на проверку в {dept.name}.",
            links=[new_link],
        )
        return ClarificationOut(
            action_suggested="split_to_new",
            explanation=f"Указана аудитория {norm.room} (вместо {incident.room}). Обращение выделено в отдельную карточку.",
            updated_link_reason=f"отделено: ауд. {norm.room}",
            is_disputed=False,
            new_incident_draft=new_draft,
        )

    return ClarificationOut(
        action_suggested="update_hypothesis",
        explanation=f"Новые сведения по {appeal.external_id} добавлены к карточке; связь сохранена для проверки сотрудником.",
        updated_link_reason=f"уточнено: {clarification_text[:48]}",
        is_disputed=False,
        updated_grouping_rationale=f"{incident.grouping_rationale} Добавлено уточнение: «{clarification_text}».",
    )


def load_departments_csv(path: str | Path) -> list[DepartmentIn]:
    depts: list[DepartmentIn] = []
    with Path(path).open("r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            dept = parse_department_row(row)
            if dept.id and dept.name:
                depts.append(dept)
    return depts


def load_appeals_csv(path: str | Path) -> list[AppealIn]:
    appeals: list[AppealIn] = []
    with Path(path).open("r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            ap = parse_appeal_row(row)
            if ap.text:
                appeals.append(ap)
    return appeals


def run_benchmark(gold_path: str | Path, departments_path: str | Path) -> BenchmarkOut:
    """Evaluate pipeline objectively on labeled dataset (supports both 500-row ChSU v2 and legacy 40-row gold)."""
    p_gold = Path(gold_path)
    p_dept = Path(departments_path)
    # Prefer benchmark_gold_v2.csv when default benchmark_gold.csv is passed alongside v2 departments
    v2_candidate = p_gold.parent / "benchmark_gold_v2.csv"
    depts = load_departments_csv(p_dept)
    is_v2_depts = any(d.id == "D01" for d in depts)
    if p_gold.name == "benchmark_gold.csv" and is_v2_depts and v2_candidate.exists():
        p_gold = v2_candidate

    with p_gold.open("r", encoding="utf-8-sig") as f:
        gold_rows = list(csv.DictReader(f))

    appeals = [parse_appeal_row(r) for r in gold_rows]

    t0 = time.perf_counter()
    result = analyze_batch(appeals, depts, use_llm=False)
    elapsed_sec = round(time.perf_counter() - t0, 3)

    pred_group: dict[str, str] = {}
    pred_dept: dict[str, str] = {}
    pred_cat: dict[str, str] = {}
    pred_safety: dict[str, bool] = {}
    pred_recurring: dict[str, bool] = {}

    for inc in result.incidents:
        for lnk in inc.links:
            pred_group[lnk.external_id] = inc.cluster_key
            pred_dept[lnk.external_id] = inc.recommended_department_id
            pred_cat[lnk.external_id] = inc.category
            pred_safety[lnk.external_id] = inc.is_safety_critical
            pred_recurring[lnk.external_id] = inc.is_recurring_wave

    def row_id(r: dict[str, str]) -> str:
        return (r.get("appeal_id") or r.get("external_id") or "").strip()

    tp = fp = fn = 0
    n = len(gold_rows)
    for i in range(n):
        for j in range(i + 1, n):
            id_i = row_id(gold_rows[i])
            id_j = row_id(gold_rows[j])
            same_gold = gold_rows[i]["gold_group_id"] == gold_rows[j]["gold_group_id"]
            same_pred = pred_group.get(id_i) == pred_group.get(id_j)
            if same_gold and same_pred:
                tp += 1
            elif not same_gold and same_pred:
                fp += 1
            elif same_gold and not same_pred:
                fn += 1

    precision = round(tp / (tp + fp), 3) if (tp + fp) > 0 else 1.0
    recall = round(tp / (tp + fn), 3) if (tp + fn) > 0 else 1.0
    f1 = round(2 * precision * recall / (precision + recall), 3) if (precision + recall) > 0 else 0.0

    cat_correct = sum(1 for r in gold_rows if pred_cat.get(row_id(r)) == r["gold_category"])
    dept_correct = sum(1 for r in gold_rows if pred_dept.get(row_id(r)) == r["gold_department_id"])

    gold_safety_ids = [row_id(r) for r in gold_rows if r["gold_is_safety_critical"].lower() == "true"]
    safety_hits = sum(1 for eid in gold_safety_ids if pred_safety.get(eid, False))
    safety_recall = round(safety_hits / max(1, len(gold_safety_ids)), 3)

    est_manual_min = round(n * 0.75, 1)
    est_assisted_min = round((elapsed_sec / 60.0) + len(result.incidents) * 0.2, 1)
    time_saved_pct = round(max(0.0, (1.0 - est_assisted_min / max(0.1, est_manual_min)) * 100.0), 1)

    if "UP-0299" in pred_group:
        hard_cases = [
            {
                "case": "Ауд. 3-21 (02.12): Отопление ≠ Сбой сети ≠ Общевузовский вход UComplex",
                "passed": len({pred_group.get("UP-0258"), pred_group.get("UP-0299"), pred_group.get("UP-0271")}) == 3,
            },
            {
                "case": "Рецидив ауд. 3-21: волна 02.12 отделена от волны 08.12 и помечена как повтор",
                "passed": pred_group.get("UP-0299") != pred_group.get("UP-0455") and pred_recurring.get("UP-0455", False),
            },
            {
                "case": "Спорная связь UComplex в ауд. 3-21 объединена с Wi-Fi как гипотеза до уточнения",
                "passed": pred_group.get("UP-0299") == pred_group.get("UP-0313"),
            },
            {
                "case": "Электробезопасность (повреждённая розетка 3-29) → CRITICAL без ложных срабатываний на зарядки",
                "passed": safety_recall == 1.0 and not pred_safety.get("UP-0480", False) and not pred_safety.get("UP-0034", False),
            },
            {
                "case": "Вежливые суффиксы («Подскажите, куда обратиться?») не рвут реальные инциденты в FAQ",
                "passed": pred_group.get("UP-0010") == pred_group.get("UP-0019") and pred_dept.get("UP-0010") == "D09",
            },
        ]
    else:
        hard_cases = [
            {
                "case": "Ауд. 305: Wi-Fi + UComplex (спорная связь)",
                "passed": pred_group.get("B001") == pred_group.get("B002") == pred_group.get("B003") != pred_group.get("B005"),
            },
            {
                "case": "Разделение внутри ИТ: Wi-Fi 305 ≠ Пароль UComplex ≠ Проектор 210",
                "passed": len({pred_group.get("B001"), pred_group.get("B005"), pred_group.get("B006")}) == 3,
            },
            {
                "case": "FAQ («как получить справку») ≠ Задержка («срок прошёл, справка не готова»)",
                "passed": pred_group.get("B008") != pred_group.get("B012") and pred_group.get("B008") == pred_group.get("B009"),
            },
            {
                "case": "Одиночные сигналы безопасности → CRITICAL",
                "passed": safety_recall == 1.0,
            },
            {
                "case": "Конфликт интересов (жалоба на сотрудника) → Независимая комиссия",
                "passed": pred_dept.get("B032") == "ethics_control",
            },
        ]

    return BenchmarkOut(
        dataset_size=n,
        expected_groups=len({r["gold_group_id"] for r in gold_rows}),
        predicted_groups=len(result.incidents),
        category_accuracy=round(cat_correct / max(1, n), 3),
        pairwise_precision=precision,
        pairwise_recall=recall,
        pairwise_f1=f1,
        false_merges=fp,
        missed_links=fn,
        routing_accuracy=round(dept_correct / max(1, n), 3),
        safety_recall=safety_recall,
        processing_seconds=elapsed_sec,
        estimated_manual_minutes=est_manual_min,
        estimated_assisted_minutes=est_assisted_min,
        time_saved_percent=time_saved_pct,
        llm_mode=result.llm_mode,
        hard_cases_summary=hard_cases,
    )
