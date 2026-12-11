"""Automated verification of UniPulse 4-stage AI core on ChSU v2 & legacy datasets (offline, zero API keys)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from openai import OpenAI

from backend.core import llm_gateway
from backend.core.normalizer import normalize_appeal, strip_polite_boilerplate
from backend.core.pipeline import (
    analyze_batch,
    load_appeals_csv,
    load_departments_csv,
    preview_appeal,
    reevaluate_clarification,
    run_benchmark,
)
from backend.core.privacy import redact_pii
from backend.core.schemas import AppealDetail, AppealIn, IncidentDetail

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"


def test_v2_demo5_grouping_anti_merge_safety_and_disputed_clarify() -> None:
    depts = load_departments_csv(DATA_DIR / "departments.csv")
    appeals = load_appeals_csv(DATA_DIR / "appeals_demo5.csv")
    assert len(appeals) == 5

    res = analyze_batch(appeals, depts, use_llm=False)
    assert len(res.incidents) == 3, f"Expected 3 incidents from 5 v2 demo appeals, got {len(res.incidents)}"

    # 1. Room 3-21 network cluster (#001 + #002 + #003) -> D12, with #002 disputed
    net_groups = [inc for inc in res.incidents if len(inc.links) == 3]
    assert len(net_groups) == 1
    group = net_groups[0]
    assert {lnk.external_id for lnk in group.links} == {"#001", "#002", "#003"}
    assert group.room == "3-21"
    assert group.building == "Учебный корпус, б-р Дудаева, 17"
    assert group.recommended_department_id == "D12"
    assert group.is_hypothesis is True

    link_002 = next(lnk for lnk in group.links if lnk.external_id == "#002")
    assert link_002.is_disputed is True
    assert link_002.clarification_question is not None

    # 2. Room 3-21 heating (#004) stays separate on the same day -> D02
    heat = next(inc for inc in res.incidents if inc.links[0].external_id == "#004")
    assert heat.recommended_department_id == "D02"
    assert heat.room == "3-21"

    # 3. Room 3-29 broken socket (#005) -> CRITICAL safety -> D02
    safety = next(inc for inc in res.incidents if inc.links[0].external_id == "#005")
    assert safety.is_safety_critical is True
    assert safety.priority == "critical"
    assert safety.recommended_department_id == "D02"

    # 4. Clarification on #002 splits to D11 (UComplex) when other sites worked
    inc_detail = IncidentDetail(
        id=1,
        cluster_key=group.cluster_key,
        title=group.title,
        is_hypothesis=True,
        category=group.category,
        intent_type=group.intent_type,
        priority=group.priority,
        confidence=group.confidence,
        appeal_count=3,
        building=group.building,
        room=group.room,
        time_window_label=group.time_window_label,
        recommended_department_id=group.recommended_department_id,
        recommended_department_name=group.recommended_department_name,
        summary=group.summary,
        grouping_rationale=group.grouping_rationale,
        recommended_action=group.recommended_action,
        appeals=[
            AppealDetail(
                id=2,
                external_id="#002",
                timestamp="2026-12-02 14:45:00",
                text=appeals[1].text,
                redacted_text=appeals[1].text,
                building=group.building,
                room="3-21",
                category="ИТ",
                intent_type="incident",
                is_disputed=True,
            )
        ],
    )
    clar = reevaluate_clarification(
        appeals[1], "Остальные сайты открывались, не работал только UComplex", inc_detail, depts
    )
    assert clar.action_suggested == "split_to_new"
    assert clar.new_incident_draft is not None
    assert clar.new_incident_draft.recommended_department_id == "D11"
    assert clar.is_disputed is False


def test_full_500_v2_dataset_quality_recurrence_and_compact_graph() -> None:
    depts = load_departments_csv(DATA_DIR / "departments_v2.csv")
    appeals = load_appeals_csv(DATA_DIR / "appeals_v2.csv")
    assert len(appeals) == 500

    res = analyze_batch(appeals, depts, use_llm=False)
    assert len(res.normalized_appeals) == 500
    assert res.elapsed_ms < 5000, f"Too slow: {res.elapsed_ms} ms"

    # Electrical hazard in 3-29 detected without false triggers on "не горит лампа" or charging station requests
    safety_incs = [i for i in res.incidents if i.is_safety_critical]
    assert len(safety_incs) == 1
    assert safety_incs[0].room == "3-29"
    assert len(safety_incs[0].links) == 11

    # Recurrence wave: 3-21 network on Dec 8 flagged as recurring wave of Dec 2
    rec_waves = [i for i in res.incidents if i.is_recurring_wave and i.room == "3-21"]
    assert len(rec_waves) == 1
    assert "02.12" in (rec_waves[0].recurrence_label or "")

    # Conditional route D09 flagged + co-executors D13 -> D05 populated
    canteen = [i for i in res.incidents if i.recommended_department_id == "D09" and len(i.links) >= 10]
    assert canteen and canteen[0].route_is_conditional is True
    stipends = [i for i in res.incidents if i.recommended_department_id == "D13"]
    assert stipends and "D05" in stipends[0].related_department_ids

    # Large 25-appeal cluster uses compact overflow node in React Flow graph (<= 11 total nodes)
    largest = max(res.incidents, key=lambda i: len(i.links))
    assert len(largest.links) >= 25
    assert len(largest.graph.nodes) <= 12
    assert any(n.type == "appeal_cluster" and n.hidden_count >= 15 for n in largest.graph.nodes)


def test_live_jury_free_text_preview() -> None:
    depts = load_departments_csv(DATA_DIR / "departments_v2.csv")
    p = preview_appeal(
        AppealIn(
            external_id="",
            timestamp="2026-12-10 11:00:00",
            text="Здравствуйте, на Дудаева в 2-05 проектор синий экран. Подскажите, куда обратиться?",
        ),
        depts,
    )
    assert p.room == "2-05"
    assert p.building == "Учебный корпус, б-р Дудаева, 17"
    assert p.intent_type == "incident"
    assert p.recommended_department_id == "D12"


def test_v2_and_legacy_benchmarks_pass() -> None:
    bm_v2 = run_benchmark(DATA_DIR / "benchmark_gold_v2.csv", DATA_DIR / "departments_v2.csv")
    assert bm_v2.pairwise_f1 >= 0.98
    assert bm_v2.routing_accuracy >= 0.99
    assert bm_v2.safety_recall == 1.0
    assert all(c["passed"] for c in bm_v2.hard_cases_summary)

    bm_leg = run_benchmark(DATA_DIR / "benchmark_gold.csv", DATA_DIR / "departments_legacy.csv")
    assert bm_leg.pairwise_f1 >= 0.85
    assert bm_leg.safety_recall == 1.0
    assert all(c["passed"] for c in bm_leg.hard_cases_summary)


@pytest.mark.parametrize(
    "text, topic, intent, dept, room, safety",
    [
        ("В 4-12 опять отвалился вайфай, к кому идти?", "wifi_net", "incident", "D12", "4-12", False),
        ("В 1-09 светильник моргает", "lighting", "incident", "D02", "1-09", False),
        ("В 1-09 дымится электрощит, сверху капает вода", "safety_elec", "incident", "D02", "1-09", True),
        ("Вода с потолка заливает щиток в 4-12", "safety_elec", "incident", "D02", "4-12", True),
        ("Щиток в 4-12 заливает с потолка", "safety_elec", "incident", "D02", "4-12", True),
        ("Розетка греется и воняет палёным пластиком", "safety_elec", "incident", "D02", None, True),
        ("Трещит и почернел плафон в 4-12", "safety_elec", "incident", "D02", "4-12", True),
        ("Сломана розетка — корпус целый, не искрит, просто нет питания", "campus_maint", "incident", "D02", None, False),
        ("Щиток без запаха гари, не дымит, не пахнет и не горит провод", "campus_maint", "incident", "D02", None, False),
        ("Розетка не искрит, но рядом дымится провод", "safety_elec", "incident", "D02", None, True),
        ("Не работает выключатель в общаге", "dorm_repair", "incident", "D06", None, False),
        ("11 декабря заказал справку об обучении, больше 6 дней тишина", "certificate_study", "process_delay", "D04", None, False),
        ("Справка с ведомостью не выдана уже 3 недели", "certificate_grades", "process_delay", "D04", None, False),
        ("Расписание не обновилось, пару перенесли в 4-12", "room_move", "incident", "D03", "4-12", False),
        ("Препод ждёт в 127, а в расписании висит старый каб", "room_move", "incident", "D03", "127", False),
        ("Здраствуйте! Какие доки нужны, чтобы перевестись? К кому идти?", "transfer_docs", "faq", "D04", None, False),
        ("Какие документы собирать на перевод?", "transfer_docs", "faq", "D04", None, False),
        ("К кому идти за справкой об обучении?", "certificate_study", "faq", "D04", None, False),
        ("В общаге трубу прорвало, хлещет кипяток", "safety_elec", "incident", "D02", None, True),
        ("Анонимная жалоба: преподаватель вымогает деньги", "conflict_ethics", "incident", "D10", None, False),
        ("Дадашев Иса Мусаевич: вайфай не работает в ауд. 4–12", "wifi_net", "incident", "D12", "4-12", False),
        ("Здраствуйте, в каб. 1-09 не работает принтер. Кому жаловаться?", "printer", "incident", "D12", "1-09", False),
    ],
)
def test_out_of_dataset_adversarial_jury_appeals(monkeypatch, text, topic, intent, dept, room, safety):
    monkeypatch.setattr(llm_gateway.get_gateway_config(), "provider", "local_fallback")
    departments = load_departments_csv(DATA_DIR / "departments_legacy.csv") + load_departments_csv(DATA_DIR / "departments.csv")
    result = preview_appeal(AppealIn(external_id="", timestamp="", text=text), departments)
    assert (result.topic, result.intent_type, result.recommended_department_id, result.room, result.is_safety_critical) == (
        topic, intent, dept, room, safety
    )
    if room in {"1-09", "4-12"}:
        assert result.building == "Учебный корпус, б-р Дудаева, 17"
    assert "Дадашев" not in result.clean_text


def test_out_of_dataset_grouping_and_singleton_copy():
    departments = load_departments_csv(DATA_DIR / "departments.csv")
    appeals = [
        AppealIn(external_id="wifi", timestamp="2026-12-10 10:00", text="В 1-09 вырубился вайфай"),
        AppealIn(external_id="heat", timestamp="2026-12-10 10:10", text="В 1-09 ледяные батареи"),
        AppealIn(external_id="flood", timestamp="2026-12-10 10:30", text="В общаге кран сорвало, хлещет кипяток"),
    ]
    result = analyze_batch(appeals, departments, use_llm=False)
    assert len(result.incidents) == 3
    incidents = {incident.links[0].external_id: incident for incident in result.incidents}
    assert "Одиночное обращение" in incidents["wifi"].summary
    assert incidents["flood"].priority == "critical"
    assert "авария водоснабжения" in incidents["flood"].title


def test_pii_and_campus_names():
    names = (
        "Дадашев Иса Мусаевич", "Ахмадова Аминат Руслановна", "Волкова Мария Ильинична",
        "Титов Пётр Ильич", "Алиев Рашид Мамед оглы", "Алиева Лейла Мамед-кызы",
        "Сообщил И. М. Дадашев", "Ахмадова А.Р.",
    )
    public = "А. Шерипова, Льва Яшина, Субры Кишиевой, А. А. Кадырова"
    masked, found = redact_pii(f"{public}. {'; '.join(names)}; +7 (999) 555-23-40; student@example.test")
    assert masked.startswith(public)
    assert masked.count("[ФИО_СКРЫТО]") == len(names)
    assert {"fio", "email", "phone"} == set(found)
    assert "Мамед" not in masked
    assert "Дадашев" not in masked
    assert redact_pii(masked) == (masked, [])
    for non_pii in (
        "В аудитории лампа неисправна",
        "Ситуация крайне критична",
        "Эта кнопка неактивна",
        "Не работают сайты и т.д. Проблема с утра",
        "В ауд. 3-21, т.е. Корпус Дудаева, нет сети",
    ):
        assert redact_pii(non_pii) == (non_pii, [])
    for suffix in ("Подскажите, к кому идти?", "Кому жаловаться?", "К кому идти?"):
        assert strip_polite_boilerplate(f"Здраствуйте, пропал интернет. {suffix}") == "пропал интернет"
    appeal = AppealIn(external_id="", timestamp="", text="В 205 холодно")
    assert normalize_appeal(appeal).building is None


def test_ollama_unknown_appeal_request_and_offline_fallback(monkeypatch):
    import openai

    requests = []
    sent_messages = []
    prediction = {"topic": "printer", "intent_type": "incident", "is_safety_critical": False, "department_id": "D12"}
    error = False

    def respond(request):
        body = json.loads(request.content)
        requests.append(request)
        sent_messages.append(body["messages"])
        assert request.url.path == "/v1/chat/completions"
        assert body["model"] == "qwen2.5:7b"
        schema = body["response_format"]["json_schema"]["schema"]
        assert set(schema["required"]) == set(prediction)
        assert schema["additionalProperties"] is False
        if error:
            raise httpx.ReadTimeout("Ollama timeout", request=request)
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(prediction)}}]})

    def client(**kwargs):
        assert kwargs["timeout"] <= 4
        assert kwargs["max_retries"] == 0
        return OpenAI(http_client=httpx.Client(transport=httpx.MockTransport(respond)), **kwargs)

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    cfg = llm_gateway.LLMGatewayConfig()
    assert cfg.base_url == "http://localhost:11434/v1"
    assert cfg.model == "qwen2.5:7b"
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:3b")
    assert llm_gateway.LLMGatewayConfig().model == "qwen2.5:3b"
    monkeypatch.setattr(llm_gateway, "_GATEWAY_CONFIG", cfg)
    monkeypatch.setattr(openai, "OpenAI", client)

    departments = load_departments_csv(DATA_DIR / "departments.csv")
    unknown = AppealIn(external_id="unknown", timestamp="", text="Дадашев Иса Мусаевич: МФУ жуёт листы.")
    known = AppealIn(external_id="known", timestamp="", text="Не работает принтер")
    assert preview_appeal(known, departments).topic == "printer"
    assert analyze_batch([unknown], departments, use_llm=False).normalized_appeals[0].topic == "general"
    assert requests == []
    result = preview_appeal(unknown, departments)
    assert result.topic == "printer"
    assert result.recommended_department_id == "D12"
    assert sent_messages[0][-1]["content"] == "[ФИО_СКРЫТО]: МФУ жуёт листы."
    batch = analyze_batch([unknown], departments)
    assert batch.llm_mode == "ollama"
    assert batch.normalized_appeals[0].topic == "printer"

    prediction.update(topic="general", department_id="D11")
    assert preview_appeal(unknown, departments).recommended_department_id == "D11"
    prediction["is_safety_critical"] = "false"
    assert preview_appeal(unknown, departments).recommended_department_id == "D01"
    prediction["is_safety_critical"] = False
    prediction["department_id"] = "D99"
    assert preview_appeal(unknown, departments).recommended_department_id == "D01"
    error = True
    request_count = len(requests)
    fallback = preview_appeal(unknown, departments)
    assert fallback.topic == "general"
    assert fallback.recommended_department_id == "D01"
    assert len(requests) == request_count + 1
