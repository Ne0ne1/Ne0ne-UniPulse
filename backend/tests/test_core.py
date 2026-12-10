"""Automated verification of UniPulse 4-stage AI core (offline mode, zero API keys required)."""

from __future__ import annotations

import csv
from pathlib import Path

from backend.core.pipeline import (
    analyze_batch,
    load_departments_csv,
    reevaluate_clarification,
    run_benchmark,
)
from backend.core.schemas import AppealDetail, AppealIn, IncidentDetail

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"


def test_classic_5_appeals_and_disputed_002() -> None:
    depts = load_departments_csv(DATA_DIR / "departments.csv")
    with (DATA_DIR / "appeals_demo5.csv").open("r", encoding="utf-8") as f:
        appeals = [
            AppealIn(
                external_id=r["external_id"],
                timestamp=r["timestamp"],
                text=r["text"],
                building=r.get("building") or None,
                room=r.get("room") or None,
            )
            for r in csv.DictReader(f)
        ]

    res = analyze_batch(appeals, depts, use_llm=False)
    assert len(res.incidents) == 3, f"Expected 3 incidents from 5 appeals, got {len(res.incidents)}"

    room305 = [inc for inc in res.incidents if len(inc.links) == 3]
    assert len(room305) == 1
    group = room305[0]
    ids = {lnk.external_id for lnk in group.links}
    assert ids == {"#001", "#002", "#003"}
    assert group.recommended_department_id == "it_service"
    assert group.is_hypothesis is True
    assert len(group.graph.nodes) >= 6

    # Verify #002 is flagged as disputed!
    link_002 = next(lnk for lnk in group.links if lnk.external_id == "#002")
    assert link_002.is_disputed is True
    assert link_002.clarification_question is not None

    # Verify live clarification splits #002 when other sites worked!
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
                timestamp="2026-12-10 09:20",
                text="В кабинете 305 не открывается UComplex.",
                redacted_text="В кабинете 305 не открывается UComplex.",
                building="Главный корпус (Шерипова 32)",
                room="305",
                category="ИТ",
                intent_type="incident",
                is_disputed=True,
            )
        ],
    )
    clar = reevaluate_clarification(appeals[1], "Остальные сайты открывались, не работал только UComplex", inc_detail, depts)
    assert clar.action_suggested == "split_to_new"
    assert clar.new_incident_draft is not None
    assert clar.is_disputed is False


def test_full_350_dataset_offline_speed_and_privacy() -> None:
    depts = load_departments_csv(DATA_DIR / "departments.csv")
    with (DATA_DIR / "appeals.csv").open("r", encoding="utf-8") as f:
        appeals = [
            AppealIn(
                external_id=r["external_id"],
                timestamp=r["timestamp"],
                text=r["text"],
                building=r.get("building") or None,
                room=r.get("room") or None,
            )
            for r in csv.DictReader(f)
        ]

    res = analyze_batch(appeals, depts, use_llm=False)
    assert len(res.normalized_appeals) == 350
    assert res.pii_redacted_count >= 2
    assert res.elapsed_ms < 10000, f"Too slow: {res.elapsed_ms} ms"
    safety_incs = [i for i in res.incidents if i.is_safety_critical]
    assert len(safety_incs) >= 2
    assert all(i.priority == "critical" for i in safety_incs)
    conflict_incs = [i for i in res.incidents if i.is_sensitive_conflict]
    assert len(conflict_incs) >= 2
    assert all(i.recommended_department_id == "ethics_control" for i in conflict_incs)


def test_holdout_benchmark_quality() -> None:
    bm = run_benchmark(DATA_DIR / "benchmark_gold.csv", DATA_DIR / "departments.csv")
    assert bm.pairwise_precision >= 0.90, f"Precision too low: {bm.pairwise_precision}"
    assert bm.pairwise_recall >= 0.85, f"Recall too low: {bm.pairwise_recall}"
    assert bm.routing_accuracy >= 0.90, f"Routing accuracy too low: {bm.routing_accuracy}"
    assert bm.safety_recall == 1.0
    assert all(c["passed"] for c in bm.hard_cases_summary), f"Failed hard cases: {bm.hard_cases_summary}"
