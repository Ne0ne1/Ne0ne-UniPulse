"""Stages 2–4: Multi-signal candidate graph, hard anti-merge vetoes, disputed-link clarify, React Flow graph, and holdout benchmark."""

from __future__ import annotations

import csv
import hashlib
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

from backend.core.embeddings import compute_similarity_matrix
from backend.core.llm_gateway import enrich_cluster_with_llm, get_gateway_config
from backend.core.normalizer import normalize_appeal
from backend.core.rag import get_kb
from backend.core.schemas import (
    AppealIn,
    AppealLink,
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

# Service tags that represent distinct hardware/software root causes and MUST NOT merge with each other
DISTINCT_CAUSE_TAGS = {
    "ucomplex_auth",
    "projector",
    "pc_hw",
    "printer",
    "audio",
    "furniture",
    "plumbing",
    "lighting",
    "elevator",
    "heating",
    "hot_water",
    "schedule",
    "certificate",
    "stipend",
    "student_card",
    "science",
    "coworking",
    "canteen",
}

# Room-scoped categories where different explicit rooms should NOT merge
ROOM_SCOPED_CATEGORIES = {"ИТ", "Оборудование", "Инфраструктура", "Образовательный процесс", "Безопасность"}

# Causal network link: wifi_net <-> ucomplex_web in same room & close time
NETWORK_COUPLED_TAGS = {"wifi_net", "ucomplex_web"}

# Clarification markers for #002 disputed link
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


def _are_buildings_conflicting(a: NormalizedAppeal, b: NormalizedAppeal) -> bool:
    return bool(a.building and b.building and a.building != b.building)


def _are_rooms_conflicting(a: NormalizedAppeal, b: NormalizedAppeal) -> bool:
    if a.category not in ROOM_SCOPED_CATEGORIES and b.category not in ROOM_SCOPED_CATEGORIES:
        return False
    return bool(a.room and b.room and a.room != b.room)


def _has_hard_veto(a: NormalizedAppeal, b: NormalizedAppeal) -> bool:
    """Hard anti-merge vetoes to prevent false merges (Case Slide 5 & Q&A #19–#20)."""
    if a.intent_type != b.intent_type:
        return True
    if a.is_safety_critical or b.is_safety_critical:
        # Safety signals stay isolated unless exact same room & building
        if not (a.is_safety_critical and b.is_safety_critical and a.room and a.room == b.room and not _are_buildings_conflicting(a, b)):
            return True
    if a.is_sensitive_conflict != b.is_sensitive_conflict:
        return True
    if a.is_sensitive_conflict and b.is_sensitive_conflict:
        # Never merge unrelated sensitive complaints
        return True
    if _are_buildings_conflicting(a, b):
        return True
    if _are_rooms_conflicting(a, b):
        return True
    if a.category != b.category:
        return True

    tags_a = set(a.service_tags)
    tags_b = set(b.service_tags)

    # Distinct IT / hardware causes must never merge (e.g. password reset vs wifi vs projector)
    if ("ucomplex_auth" in tags_a) != ("ucomplex_auth" in tags_b):
        return True

    distinct_a = tags_a & DISTINCT_CAUSE_TAGS
    distinct_b = tags_b & DISTINCT_CAUSE_TAGS
    if distinct_a and distinct_b and not (distinct_a & distinct_b):
        return True

    # If one is wifi_net and the other has an unrelated distinct cause (like pc_hw/projector), veto
    if ("wifi_net" in tags_a and distinct_b) or ("wifi_net" in tags_b and distinct_a):
        return True

    # Time window veto for room-scoped incidents (> 180 min apart -> separate incidents)
    if a.category in ROOM_SCOPED_CATEGORIES and a.timestamp_minutes is not None and b.timestamp_minutes is not None:
        if abs(a.timestamp_minutes - b.timestamp_minutes) > 180:
            return True

    return False


def _pair_score(a: NormalizedAppeal, b: NormalizedAppeal, sem_sim: float) -> tuple[float, list[str]]:
    """Compute interpretable multi-signal link score in [0, 1] + human-readable evidence reasons."""
    reasons: list[str] = []
    tags_a = set(a.service_tags)
    tags_b = set(b.service_tags)
    shared_tags = tags_a & tags_b

    loc_score = 0.0
    if a.room and b.room and a.room == b.room:
        loc_score = 1.0
        reasons.append(f"одна аудитория ({a.room})")
    elif a.building and b.building and a.building == b.building:
        loc_score = 0.55
        reasons.append(f"один корпус ({a.building})")

    time_score = 0.0
    if a.timestamp_minutes is not None and b.timestamp_minutes is not None:
        dt = abs(a.timestamp_minutes - b.timestamp_minutes)
        if dt <= 30:
            time_score = 1.0
            reasons.append(f"близкое время ({dt} мин)")
        elif dt <= 90:
            time_score = 0.7
            reasons.append(f"интервал {dt} мин")
        elif dt <= 360:
            time_score = 0.35
    elif a.class_period and b.class_period and a.class_period == b.class_period:
        time_score = 0.9
        reasons.append(f"одна пара ({a.class_period}-я)")

    srv_score = 0.0
    is_net_coupled = (
        bool(tags_a & NETWORK_COUPLED_TAGS)
        and bool(tags_b & NETWORK_COUPLED_TAGS)
        and bool((tags_a | tags_b) & {"wifi_net"})
    )
    if shared_tags:
        srv_score = 1.0
        reasons.append("общий сервис/тема")
    elif is_net_coupled:
        srv_score = 0.92
        reasons.append("возможная сетевая связь (Wi-Fi ↔ UComplex)")

    # Weighted combination tuned for high precision & strong recall
    if a.room and b.room and a.room == b.room and (shared_tags or is_net_coupled):
        score = 0.25 * sem_sim + 0.35 * loc_score + 0.15 * time_score + 0.25 * srv_score
    elif a.intent_type in {"process_delay", "faq", "suggestion"} and shared_tags:
        score = 0.30 * sem_sim + 0.10 * loc_score + 0.20 * time_score + 0.45 * srv_score
    elif not a.room and not b.room and shared_tags:
        # University-wide / non-room-scoped service issue (e.g. UComplex login, stipend, dorm water)
        score = 0.30 * sem_sim + 0.15 * loc_score + 0.20 * time_score + 0.42 * srv_score
    else:
        score = 0.45 * sem_sim + 0.25 * loc_score + 0.10 * time_score + 0.20 * srv_score

    return round(min(1.0, float(score)), 3), reasons


def _route_department(
    members: list[NormalizedAppeal],
    departments: list[DepartmentIn],
) -> DepartmentIn:
    """Match cluster to responsible department using structured справочник + conflict-of-interest guard."""
    by_id = {d.id: d for d in departments}

    if any(m.is_safety_critical for m in members) and "safety_security" in by_id:
        return by_id["safety_security"]
    if any(m.is_sensitive_conflict for m in members) and "ethics_control" in by_id:
        return by_id["ethics_control"]

    primary_cat = members[0].category
    for d in departments:
        if primary_cat in d.categories:
            return d

    combined_text = " ".join(m.redacted_text.lower() for m in members)
    best_dept = departments[0] if departments else DepartmentIn(id="it_service", name="ИТ-служба ЧГУ", area="ИТ")
    best_hits = -1
    for d in departments:
        if d.id == "ethics_control":
            continue
        hits = sum(1 for kw in d.keywords if kw and kw.lower() in combined_text)
        if hits > best_hits:
            best_hits = hits
            best_dept = d
    return best_dept


def _compute_priority(members: list[NormalizedAppeal]) -> PriorityLevel:
    if any(m.is_safety_critical for m in members):
        return "critical"
    if any(m.is_sensitive_conflict for m in members):
        return "high"
    intent = members[0].intent_type
    count = len(members)
    if intent == "faq" or intent == "suggestion":
        return "low"
    if count >= 5:
        return "critical"
    if count >= 3:
        return "high"
    if intent == "process_delay" or count == 2:
        return "medium"
    return "low"


def _format_time_window(members: list[NormalizedAppeal]) -> str:
    mins = [m.timestamp_minutes for m in members if m.timestamp_minutes is not None]
    if len(members) == 1:
        return members[0].timestamp or "время не указано"
    if not mins:
        return f"{len(members)} обращений"
    span = max(mins) - min(mins)
    if span == 0:
        return f"{len(members)} обр. одновременно"
    if span < 60:
        return f"{len(members)} обр. за {span} мин"
    hours = round(span / 60, 1)
    return f"{len(members)} обр. за {hours} ч"


def _detect_disputed_link(
    member: NormalizedAppeal,
    members: list[NormalizedAppeal],
) -> tuple[bool, Optional[str], Optional[str]]:
    """Flag partial-evidence links like #002 (UComplex down in Room 305 without confirming other sites)."""
    if len(members) < 2:
        return False, None, None

    member_tags = set(member.service_tags)
    cluster_tags = set().union(*(set(m.service_tags) for m in members))

    # Classic Case #002: mentions UComplex/portal only, grouped with Wi-Fi outage in same room
    if "ucomplex_web" in member_tags and "wifi_net" not in member_tags and "wifi_net" in cluster_tags:
        loc = f"ауд. {member.room}" if member.room else "аудитории"
        return (
            True,
            f"Совпали {loc} и время, но из сообщения неизвестно, работали ли другие сайты.",
            f"В {loc} не открывался только UComplex или другие сайты тоже не работали?",
        )

    # Missing location when merged into a room-specific cluster
    cluster_rooms = {m.room for m in members if m.room}
    if not member.room and len(cluster_rooms) == 1:
        room = next(iter(cluster_rooms))
        return (
            True,
            f"Схожая тема и время, но в обращении не указана аудитория (группа относится к ауд. {room}).",
            f"Уточните, пожалуйста, проблема наблюдалась именно в аудитории {room}?",
        )

    return False, None, None


def _default_cluster_copy(
    members: list[NormalizedAppeal],
    dept: DepartmentIn,
    building: Optional[str],
    room: Optional[str],
) -> tuple[str, str, str]:
    tags = set().union(*(set(m.service_tags) for m in members))
    loc_suffix = f" в ауд. {room}" if room else (f" ({building})" if building else "")
    intent = members[0].intent_type
    cat = members[0].category

    if any(m.is_safety_critical for m in members):
        title = f"КРИТИЧНО: угроза безопасности{loc_suffix}"
        summary = f"Одиночный критический сигнал безопасности ({members[0].redacted_text}). Требуется немедленная проверка."
        action = f"Срочно направить дежурную группу ({dept.name}) на место без ожидания повторов."
        return title, summary, action

    if any(m.is_sensitive_conflict for m in members):
        title = f"Конфиденциальное обращение: проверка этики / конфликта интересов"
        summary = "Чувствительная жалоба на сотрудника/подразделение. Автоматическая отправка в обвиняемое подразделение заблокирована."
        action = f"Передать на независимую проверку ({dept.name}) с сокрытием данных заявителя."
        return title, summary, action

    if intent == "faq":
        topic = "получение справок" if "certificate" in tags else cat.lower()
        title = f"Справочные запросы: {topic}"
        summary = f"Выявлено {len(members)} типовых информационных вопросов (не системный сбой). Можно закрыть через базу знаний UComplex."
        action = "Опубликовать/показать быструю памятку из базы знаний (заявка на ремонт не требуется)."
        return title, summary, action

    if intent == "process_delay":
        if "certificate" in tags:
            title = f"Возможная задержка выдачи справок{loc_suffix}"
            summary = f"Зафиксировано {len(members)} независимых обращений о превышении сроков подготовки справок."
            action = f"Передать в {dept.name}: проверить очередь неподписанных справок и сроки выдачи."
            return title, summary, action
        if "stipend" in tags:
            title = f"Возможная задержка выплаты стипендии{loc_suffix}"
            summary = f"Поступило {len(members)} обращений студентов о непоступлении стипендии в срок."
            action = f"Передать в {dept.name}: сверить банковский реестр и опубликовать разъяснение."
            return title, summary, action

    if intent == "suggestion":
        title = f"Предложение по улучшению{loc_suffix}"
        summary = f"Инициатива от студентов/сотрудников ({len(members)} обр.): {members[0].redacted_text[:120]}"
        action = f"Передать на рассмотрение в {dept.name}."
        return title, summary, action

    if "wifi_net" in tags:
        title = f"Возможный сбой сети{loc_suffix}"
        summary = f"Объединено {len(members)} обращений о проблемах с интернетом/сетью{loc_suffix}. Причина является гипотезой до проверки."
        action = f"Передать на проверку в {dept.name}: проверить Wi-Fi, коммутатор и доступность сайтов{loc_suffix}."
    elif "ucomplex_auth" in tags:
        title = "Проблемы входа / пароля в UComplex"
        summary = f"Зафиксировано {len(members)} обращений об ошибках авторизации в личном кабинете."
        action = f"Передать в {dept.name}: проверить сервис сброса паролей и учётные записи."
    elif "projector" in tags:
        title = f"Неисправность проектора{loc_suffix}"
        summary = f"Сообщения о поломке проектора{loc_suffix} ({len(members)} обр.)."
        action = f"Передать в {dept.name}: проверить лампу проектора и кабель HDMI{loc_suffix}."
    elif "heating" in tags:
        title = f"Проблема с отоплением{loc_suffix}"
        summary = f"Поступило {len(members)} обращений о холодных батареях{loc_suffix}."
        action = f"Передать в {dept.name}: проверить стояк отопления и температуру{loc_suffix}."
    elif "hot_water" in tags:
        title = f"Отсутствие горячей воды{loc_suffix}"
        summary = f"Зафиксировано {len(members)} обращений об отсутствии горячей воды{loc_suffix}."
        action = f"Передать в {dept.name}: проверить подачу горячей воды и уведомить жильцов."
    elif "schedule" in tags:
        title = f"Накладка в расписании{loc_suffix}"
        summary = f"Выявлено {len(members)} обращений о конфликте расписания{loc_suffix}."
        action = f"Передать в {dept.name}: развести пересекающиеся группы по свободным аудиториям."
    elif "elevator" in tags:
        title = f"Неисправность лифта{loc_suffix}"
        summary = f"Поступило {len(members)} обращений о неработающем лифте{loc_suffix}."
        action = f"Передать в {dept.name}: срочно вызвать лифтовую службу."
    elif "lighting" in tags:
        title = f"Проблема с освещением{loc_suffix}"
        summary = f"Поступило {len(members)} обращений о неработающем освещении{loc_suffix}."
        action = f"Передать в {dept.name}: заменить перегоревшие лампы{loc_suffix}."
    else:
        short = members[0].redacted_text.strip().rstrip(".")
        title = short[:72] + ("…" if len(short) > 72 else "")
        summary = f"Отдельное обращение ({cat}): {members[0].redacted_text}"
        action = f"Передать на проверку в {dept.name}."

    return title, summary, action


def build_evidence_graph(
    incident_title: str,
    category: str,
    building: Optional[str],
    room: Optional[str],
    dept_name: str,
    is_critical: bool,
    appeals_with_links: list[dict[str, Any]],
) -> EvidenceGraph:
    """Build deterministic React Flow nodes & edges explaining why appeals were linked."""
    nodes: list[GraphNode] = []
    edges: list[GraphEdge] = []

    inc_node_id = "incident_hub"
    dept_node_id = "dept_target"
    loc_label = f"Ауд. {room}" if room else (building or category)
    loc_node_id = "context_hub"

    # Column 1: Appeals
    for idx, item in enumerate(appeals_with_links):
        ext_id = str(item.get("external_id", f"#{idx + 1}"))
        txt = str(item.get("redacted_text") or item.get("text") or "")
        short = txt[:46] + ("…" if len(txt) > 46 else "")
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
                position={"x": 20.0, "y": float(idx * 105)},
            )
        )
        edge_label = "Спорная связь (!)" if is_disp else str(item.get("link_reason") or "смысловая связь")[:36]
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

    mid_y = max(0.0, (len(appeals_with_links) - 1) * 52.5)

    # Column 2: Shared Context Hub (Location / Service)
    nodes.append(
        GraphNode(
            id=loc_node_id,
            type="location" if (room or building) else "service",
            label=loc_label,
            subtitle=building if (room and building) else category,
            position={"x": 360.0, "y": mid_y},
        )
    )

    # Column 3: Incident Hypothesis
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
            label=f"{len(appeals_with_links)} обр.",
            animated=is_critical,
        )
    )

    # Column 4: Recommended Department
    nodes.append(
        GraphNode(
            id=dept_node_id,
            type="department",
            label=dept_name,
            subtitle="Рекомендуемое подразделение",
            position={"x": 960.0, "y": mid_y},
        )
    )
    edges.append(
        GraphEdge(
            id=f"e_{inc_node_id}_{dept_node_id}",
            source=inc_node_id,
            target=dept_node_id,
            label="маршрут",
        )
    )

    return EvidenceGraph(nodes=nodes, edges=edges)


def analyze_batch(
    appeals: list[AppealIn],
    departments: list[DepartmentIn],
    existing: Optional[list[IncidentSummary]] = None,
    use_llm: bool = True,
) -> BatchAnalysisOut:
    """Stateless 4-stage hybrid analysis: Privacy+Normalizer -> Local Graph -> LLM+RAG -> Drafts."""
    t0 = time.perf_counter()
    normalized = [normalize_appeal(a) for a in appeals]
    n = len(normalized)
    pii_count = sum(1 for a in normalized if a.pii_detected)

    if n == 0:
        return BatchAnalysisOut(
            normalized_appeals=[],
            incidents=[],
            llm_mode=get_gateway_config().active_mode(),
            pii_redacted_count=0,
            elapsed_ms=0,
        )

    texts = [a.redacted_text for a in normalized]
    sim_mat = compute_similarity_matrix(texts)

    # Union-Find clustering with hard anti-merge vetoes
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

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        groups[find(i)].append(i)

    kb = get_kb()
    incidents: list[IncidentDraft] = []
    used_mode: LLMMode = "local_fallback"
    llm_enrichment_budget = 8  # Only enrich top multi-appeal / critical clusters to stay fast!

    # Sort groups so multi-appeal & safety critical get priority for LLM synthesis
    sorted_groups = sorted(
        groups.values(),
        key=lambda idxs: (
            any(normalized[k].is_safety_critical for k in idxs),
            len(idxs),
        ),
        reverse=True,
    )

    for idxs in sorted_groups:
        members = [normalized[k] for k in idxs]
        buildings = [m.building for m in members if m.building]
        rooms = [m.room for m in members if m.room]
        building = max(set(buildings), key=buildings.count) if buildings else None
        room = max(set(rooms), key=rooms.count) if rooms else None

        dept = _route_department(members, departments)
        priority = _compute_priority(members)
        is_safety = any(m.is_safety_critical for m in members)
        is_conflict = any(m.is_sensitive_conflict for m in members)

        title, summary, action = _default_cluster_copy(members, dept, building, room)

        if use_llm and llm_enrichment_budget > 0 and (len(members) >= 2 or is_safety):
            title, summary, action, mode = enrich_cluster_with_llm(
                [m.redacted_text for m in members],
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
        needs_review = disputed_any or is_conflict or is_safety or confidence < 0.75

        if len(members) > 1:
            rationale = (
                f"Объединено {len(members)} обращений ({', '.join(m.external_id for m in members[:6])}"
                f"{'…' if len(members) > 6 else ''}). Основания: {', '.join(sorted(all_reasons))}. "
                + ("Есть спорная связь — рекомендуется уточнение." if disputed_any else "Причина требует подтверждения сотрудником.")
            )
        else:
            rationale = "Самостоятельное обращение: не найдено достаточных оснований для объединения с другими проблемами."

        rag_query = f"{title} {members[0].redacted_text} {building or ''} {room or ''}"
        rag_sources = kb.search(rag_query, category=members[0].category, top_k=2)

        key_raw = f"{members[0].category}|{members[0].intent_type}|{building or ''}|{room or ''}|{','.join(sorted(m.external_id for m in members))}"
        cluster_key = "inc_" + hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:12]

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
            category=members[0].category,
            building=building,
            room=room,
            dept_name=dept.name,
            is_critical=priority == "critical",
            appeals_with_links=graph_items,
        )

        incidents.append(
            IncidentDraft(
                cluster_key=cluster_key,
                title=title,
                is_hypothesis=True,
                category=members[0].category,
                intent_type=members[0].intent_type,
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
    """Re-evaluate a disputed appeal link (e.g. #002) after student/staff clarification."""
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
        )
    )

    # Case 1: Other sites worked -> UComplex-specific issue -> SPLIT from room Wi-Fi incident!
    if any(marker in low for marker in OTHER_SITES_WORKED_MARKERS):
        dept = _route_department([norm], departments)
        loc_str = f" в ауд. {norm.room}" if norm.room else ""
        new_title = f"Локальный сбой доступа к UComplex{loc_str} (при рабочем интернете)"
        new_summary = (
            f"После уточнения по {appeal.external_id} установлено: остальные сайты открывались, "
            f"недоступен именно UComplex. Исключено из сетевого сбоя Wi-Fi."
        )
        new_action = f"Передать в {dept.name}: проверить доступность сервера UComplex / DNS / сессию."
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
            dept_name=dept.name,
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
        )
        new_draft = IncidentDraft(
            cluster_key=f"inc_clarified_{appeal.external_id.lstrip('#')}",
            title=new_title,
            is_hypothesis=True,
            category="ИТ",
            intent_type="incident",
            priority="medium",
            confidence=0.92,
            needs_human_review=False,
            building=norm.building or incident.building,
            room=norm.room or incident.room,
            time_window_label=appeal.timestamp,
            summary=new_summary,
            grouping_rationale=f"Выделено из «{incident.title}» после уточнения: «{clarification_text}».",
            recommended_department_id=dept.id,
            recommended_department_name=dept.name,
            recommended_action=new_action,
            rag_sources=get_kb().search(new_title, category="ИТ", top_k=1),
            links=[new_link],
            graph=new_graph,
        )
        return ClarificationOut(
            action_suggested="split_to_new",
            explanation=(
                f"Уточнение «{clarification_text}» показало, что интернет работал, а не открывался "
                f"только UComplex. Обращение {appeal.external_id} отделено от группы Wi-Fi в самостоятельную проблему."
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
        dept = _route_department([norm], departments)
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

    # Default: Keep and attach new context
    return ClarificationOut(
        action_suggested="update_hypothesis",
        explanation=f"Новые сведения по {appeal.external_id} добавлены к карточке; связь сохранена для проверки сотрудником.",
        updated_link_reason=f"уточнено: {clarification_text[:48]}",
        is_disputed=False,
        updated_grouping_rationale=f"{incident.grouping_rationale} Добавлено уточнение: «{clarification_text}».",
    )


def load_departments_csv(path: str | Path) -> list[DepartmentIn]:
    depts: list[DepartmentIn] = []
    with Path(path).open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            depts.append(
                DepartmentIn(
                    id=row["id"].strip(),
                    name=row["name"].strip(),
                    area=row.get("area", "").strip(),
                    categories=[c.strip() for c in row.get("categories", "").split("|") if c.strip()],
                    keywords=[k.strip() for k in row.get("keywords", "").split(",") if k.strip()],
                    escalation_contact=row.get("escalation_contact") or None,
                    is_demo=str(row.get("is_demo", "true")).lower() == "true",
                )
            )
    return depts


def run_benchmark(gold_path: str | Path, departments_path: str | Path) -> BenchmarkOut:
    """Evaluate pipeline objectively on labeled holdout dataset (pairwise Precision/Recall/F1 + time saved)."""
    departments = load_departments_csv(departments_path)
    gold_rows: list[dict[str, str]] = []
    with Path(gold_path).open("r", encoding="utf-8") as f:
        gold_rows = list(csv.DictReader(f))

    appeals = [
        AppealIn(
            external_id=r["external_id"],
            timestamp=r["timestamp"],
            text=r["text"],
            building=r.get("building") or None,
            room=r.get("room") or None,
        )
        for r in gold_rows
    ]

    t0 = time.perf_counter()
    result = analyze_batch(appeals, departments, use_llm=False)
    elapsed_sec = round(time.perf_counter() - t0, 3)

    # Map external_id -> predicted cluster_key, category, dept, safety
    pred_group: dict[str, str] = {}
    pred_dept: dict[str, str] = {}
    pred_cat: dict[str, str] = {}
    pred_safety: dict[str, bool] = {}

    for inc in result.incidents:
        for lnk in inc.links:
            pred_group[lnk.external_id] = inc.cluster_key
            pred_dept[lnk.external_id] = inc.recommended_department_id
            pred_cat[lnk.external_id] = inc.category
            pred_safety[lnk.external_id] = inc.is_safety_critical

    # Pairwise grouping metrics
    tp = fp = fn = 0
    n = len(gold_rows)
    for i in range(n):
        for j in range(i + 1, n):
            id_i = gold_rows[i]["external_id"]
            id_j = gold_rows[j]["external_id"]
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

    cat_correct = sum(1 for r in gold_rows if pred_cat.get(r["external_id"]) == r["gold_category"])
    dept_correct = sum(1 for r in gold_rows if pred_dept.get(r["external_id"]) == r["gold_department_id"])

    gold_safety_ids = [r["external_id"] for r in gold_rows if r["gold_is_safety_critical"].lower() == "true"]
    safety_hits = sum(1 for eid in gold_safety_ids if pred_safety.get(eid, False))
    safety_recall = round(safety_hits / max(1, len(gold_safety_ids)), 3)

    # Transparent time estimate: manual ~45 sec/appeal vs UniPulse auto + 12 sec human review per incident card
    est_manual_min = round(n * 0.75, 1)
    est_assisted_min = round((elapsed_sec / 60.0) + len(result.incidents) * 0.2, 1)
    time_saved_pct = round(max(0.0, (1.0 - est_assisted_min / max(0.1, est_manual_min)) * 100.0), 1)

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
