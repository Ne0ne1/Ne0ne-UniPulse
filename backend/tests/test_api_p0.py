"""End-to-end smoke tests for the P0 API with an isolated SQLite database."""

import csv
import io
import json
import sqlite3
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from backend.core import llm_gateway, pipeline
from backend.core.campus import OFFICIAL_CHSU_BUILDINGS
from backend.core.llm_gateway import get_gateway_config
from backend.db.database import APPEAL_COLUMNS, INCIDENT_COLUMNS
from backend.main import ROOT, create_app
from backend.services import email_notifier


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(get_gateway_config(), "provider", "local_fallback")
    monkeypatch.setenv("UNIPULSE_USE_FASTEMBED", "0")
    for name in ("SMTP_USER", "SMTP_PASS", "NOTIFY_TEST_EMAIL"):
        monkeypatch.setenv(name, "")
    path = tmp_path / "p0.db"
    with TestClient(create_app(database_path=path)) as test_client:
        yield test_client
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def upload(client, rows, departments=None):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["external_id", "timestamp", "text", "building", "room", "is_anonymous"])
    writer.writerows(rows)
    files = {"appeals_file": ("appeals.csv", output.getvalue().encode(), "text/csv")}
    if departments:
        files["departments_file"] = ("departments.csv", departments.encode(), "text/csv")
    response = client.post("/api/import/csv", files=files)
    assert response.status_code == 200, response.text
    return response.json()


def detail(client, incident_id, role="staff"):
    response = client.get(f"/api/incidents/{incident_id}", params={"role": role})
    assert response.status_code == 200, response.text
    return response.json()


def action(client, incident_id, action_type, **kwargs):
    response = client.post(f"/api/incidents/{incident_id}/actions", json={"action": action_type, **kwargs})
    assert response.status_code == 200, response.text
    return response.json()


def test_demo_import_and_duplicate_export(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/departments").json()
    response = client.post("/api/import/csv?use_demo=true")
    first = response.json()
    assert first["imported"] == 500
    assert first["llm_mode"] == "local_fallback"
    duplicate = client.post("/api/import/csv?use_demo=true&demo_set=350").json()
    assert duplicate["imported"] == 0
    assert duplicate["skipped_duplicates"] == first["imported"]
    assert client.get("/api/analytics/summary").json()["total_appeals"] == first["imported"]
    groups = client.get("/api/incidents?only_groups=true&search=СЕТИ").json()
    assert groups and all(group["appeal_count"] > 1 for group in groups)
    response = client.get("/api/export/incidents?format=csv")
    assert response.headers["content-disposition"].endswith('filename="incidents.csv"')
    assert len(list(csv.DictReader(io.StringIO(response.text)))) == first["incidents_created"]
    assert len(client.get("/api/export/incidents?format=json").json()) == first["incidents_created"]
    assert client.get("/api/benchmark/run").json()["dataset_size"] > 0

    all_items = client.get("/api/incidents").json()
    assert all_items[0]["is_safety_critical"] and all_items[0]["priority"] == "critical"

    assert client.post("/api/demo/reset").json()["status"] == "ok"
    assert client.get("/api/incidents").json() == []
    demo5 = client.post("/api/import/csv?use_demo=true&demo_set=5").json()
    assert demo5["imported"] == 5 and demo5["incidents_created"] == 3


def test_incremental_import_respects_manual_actions(client):
    bid = "Главный корпус (Шерипова 32)"
    upload(client, [["", "2026-12-10 09:10", "В аудитории 305 пропал интернет.", bid, "305", False]])
    duplicate = upload(client, [["", "2026-12-10 09:10", " в аудитории 305  пропал интернет. ", bid, "305", False]])
    assert duplicate["imported"] == 0 and duplicate["skipped_duplicates"] == 1
    original = client.get("/api/incidents").json()[0]
    second = upload(client, [
        ["wifi-2", "2026-12-10 09:15", "В аудитории 305 пропал интернет.", bid, "305", False],
    ])
    assert second["incidents_updated"] == 1
    incident_id = original["id"]
    confirmed = action(client, incident_id, "confirm")
    assert confirmed["locked_by_human"] and not confirmed["is_hypothesis"]
    third = upload(client, [
        ["wifi-3", "2026-12-10 09:19", "В аудитории 305 пропал интернет.", bid, "305", False],
    ], "id,name,area\nops,Дежурная служба,Прочее\n")
    assert third["incidents_created"] == 1 and third["incidents_updated"] == 0
    group = detail(client, incident_id)
    assert group["appeal_count"] == 2 and group["cluster_key"] == confirmed["cluster_key"]

    routed = action(client, incident_id, "route", department_id="ops")
    assert routed["status"] == "routed"
    assert any(node["label"] == "Дежурная служба" for node in routed["graph"]["nodes"])
    action(client, incident_id, "status_change", status="resolved")
    assert action(client, incident_id, "reopen")["reopen_count"] == 1
    assert action(client, incident_id, "escalate")["priority"] == "high"
    outbox = client.get("/api/notifications/outbox", params={"incident_id": incident_id}).json()
    assert [email["trigger_type"] for email in outbox] == ["escalate", "route"]
    assert all(email["status"] == "outbox_demo" for email in outbox)

    appeal_id = group["appeals"][0]["id"]
    split = action(client, incident_id, "split_appeal", appeal_id=appeal_id)
    split_id = split["events"][-1]["payload"]["created_incident_id"]
    assert split["appeal_count"] == 1
    assert detail(client, split_id)["appeals"][0]["id"] == appeal_id
    merged = action(client, split_id, "merge_into", target_incident_id=incident_id)
    assert merged["appeal_count"] == 2 and merged["locked_by_human"]
    assert sum(node["type"] == "appeal" for node in merged["graph"]["nodes"]) == 2
    response = client.get(f"/api/incidents/{split_id}", params={"role": "student", "follow_merge": True})
    assert response.json()["id"] == incident_id and response.json()["appeals"] == []
    assert action(client, incident_id, "split_appeal", appeal_id=appeal_id)["appeal_count"] == 1


def test_clarification_preserves_id_and_locked_fields(client):
    path = ROOT / "data/appeals_demo5.csv"
    response = client.post("/api/import/csv", files={"appeals_file": (path.name, path.read_bytes())})
    assert response.status_code == 200, response.text
    group = client.get("/api/incidents?only_groups=true").json()[0]
    incident_id = group["id"]
    initial = action(client, incident_id, "confirm")
    disputed = next(appeal for appeal in initial["appeals"] if appeal["external_id"] == "#002")
    assert disputed["is_disputed"]
    appeal_id = disputed["id"]

    response = client.post(f"/api/appeals/{appeal_id}/clarify", json={
        "clarification_text": "остальные сайты открывались",
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["action_applied"] == "split_to_new"
    assert result["updated_incident"]["appeal_count"] == initial["appeal_count"] - 1
    for field in ("title", "grouping_rationale", "locked_by_human", "status"):
        assert result["updated_incident"][field] == initial[field]
    appeal = result["created_incident"]["appeals"][0]
    assert appeal["id"] == appeal_id
    assert appeal["clarification_answer"] == "остальные сайты открывались"
    assert not appeal["is_disputed"]
    assert result["created_incident"]["events"][0]["event_type"] == "clarification_split"


def test_kb_suggest_returns_ranked_sources(client):
    assert client.get("/api/kb/suggest", params={"q": " а "}).json() == []
    assert client.get("/api/kb/suggest", params={"q": "справка", "limit": 0}).json()["error"]["code"] == "VALIDATION_ERROR"
    query = "как получить справку об обучении"
    response = client.get("/api/kb/suggest", params={"q": query})
    assert response.status_code == 200
    sources = response.json()
    assert len(sources) == 2
    assert sources[0]["doc_id"] == "reg-02"
    assert len({source["doc_id"] for source in sources}) == 2
    assert all("справ" in source["title"].lower() for source in sources)
    assert client.get("/api/kb/suggest", params={"q": query, "limit": 1}).json() == sources[:1]
    assert len(client.get("/api/kb/suggest", params={"q": query, "limit": 99}).json()) <= 4


def test_disputed_appeals_tracks_open_clarifications(client):
    assert client.get("/api/appeals/disputed").json() == []
    response = client.post("/api/import/csv?use_demo=true&demo_set=5")
    assert response.status_code == 200, response.text
    disputed, = client.get("/api/appeals/disputed").json()
    assert disputed["external_id"] == "#002"
    incident_id = disputed["incident_id"]
    incident = detail(client, incident_id)
    appeal = next(appeal for appeal in incident["appeals"] if appeal["external_id"] == "#002")
    assert disputed == {
        "appeal_id": appeal["id"], "external_id": "#002", "incident_id": incident_id,
        "incident_title": incident["title"], "timestamp": appeal["timestamp"],
        "text": appeal["redacted_text"], "disputed_reason": appeal["disputed_reason"],
        "clarification_question": appeal["clarification_question"],
    }

    action(client, incident_id, "status_change", status="resolved")
    assert client.get("/api/appeals/disputed").json() == []
    action(client, incident_id, "reopen")
    assert client.get("/api/appeals/disputed").json() == [disputed]

    response = client.post(f"/api/appeals/{appeal['id']}/clarify", json={
        "clarification_text": "Другие сайты тоже не открывались, интернета не было",
        "source": "staff_edit",
    })
    assert response.status_code == 200, response.text
    clarification = response.json()
    assert clarification["action_applied"] == "keep"
    assert clarification["updated_incident"]["appeal_count"] == 3
    assert not clarification["updated_incident"]["has_disputed_links"]
    assert client.get("/api/appeals/disputed").json() == []


def test_appeal_intake_classifies_and_assigns_new_ticket(client):
    invalid = client.post("/api/appeals/intake", json={"text": "  а  "})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "VALIDATION_ERROR"
    assert client.get("/api/incidents").json() == []

    payload = {
        "text": " Запах гари из розетки в ауд. 108 ",
        "building": "Главный корпус",
        "room": "108",
        "is_anonymous": True,
        "attachment_name": r"C:\fakepath\socket.jpg",
    }
    response = client.post("/api/appeals/intake", json=payload)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["external_id"].startswith("#UC-")
    assert result["priority"] == "critical"
    assert result["category"] == "Безопасность"
    assert result["intent_type"] == "incident"
    assert result["is_safety_critical"]
    incident = detail(client, result["incident_id"])
    for field in ("status", "rag_sources", "priority", "category", "intent_type", "is_safety_critical"):
        assert result[field] == incident[field]
    assert result["incident_title"] == incident["title"]
    appeal, = incident["appeals"]
    assert appeal["id"] == result["appeal_id"]
    assert appeal["external_id"] == result["external_id"]
    assert appeal["source"] == "ucomplex_widget"
    assert appeal["is_anonymous"] and appeal["room"] == "108"
    assert appeal["text"] == "Запах гари из розетки в ауд. 108\n\nФото: socket.jpg"
    assert datetime.fromisoformat(appeal["timestamp"])
    assert client.get("/api/incidents").json()[0]["id"] == result["incident_id"]

    another = client.post("/api/appeals/intake", json=payload)
    assert another.status_code == 200, another.text
    assert another.json()["external_id"] != result["external_id"]


def test_role_views_and_errors(client):
    raw_text = "Секретное обращение. Мой адрес test@example.org."
    upload(client, [["A-1", "2026-12-10 09:10", raw_text, "", "", True]])
    incident_id = client.get("/api/incidents").json()[0]["id"]
    staff = detail(client, incident_id)
    assert staff["appeals"][0]["text"] == raw_text
    assert "test@example.org" not in staff["appeals"][0]["redacted_text"]
    manager = detail(client, incident_id, "executive")
    assert manager["appeals"][0]["text"] == "" and manager["appeal_count"] == 1
    assert "Секретное обращение" not in str(manager)
    student = detail(client, incident_id, "student")
    assert student["appeals"] == [] and student["graph"]["nodes"] == [] and student["role_notice"]

    assert client.get("/api/incidents/9999").json()["error"]["code"] == "NOT_FOUND"
    assert client.post("/api/import/csv").json()["error"]["code"] == "VALIDATION_ERROR"
    response = client.post(f"/api/incidents/{incident_id}/actions",
                           json={"action": "split_appeal", "appeal_id": staff["appeals"][0]["id"]})
    assert response.status_code == 409 and response.json()["error"]["code"] == "CONFLICT"
    response = client.get("/api/health", headers={"Origin": "http://localhost:3000"})
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_import_rolls_back_if_core_fails(client, monkeypatch):
    def fail(*args):
        raise RuntimeError("Simulated processing failure")

    content = b"external_id,timestamp,text\nretry-1,2026-12-10 09:00,Test appeal\n"
    with monkeypatch.context() as patch:
        patch.setattr(pipeline, "analyze_batch", fail)
        response = client.post("/api/import/csv", files={"appeals_file": ("appeals.csv", content)})
        assert response.status_code == 500
        assert response.json()["error"]["code"] == "INTERNAL_ERROR"

    response = client.post("/api/import/csv", files={"appeals_file": ("appeals.csv", content)})
    assert response.status_code == 200 and response.json()["imported"] == 1


def test_notification_privacy_and_outbox_reset(client, monkeypatch):
    def unexpected_smtp(*args, **kwargs):
        pytest.fail("Offline outbox attempted to use SMTP")

    monkeypatch.setattr(email_notifier.smtplib, "SMTP", unexpected_smtp)
    name = "Пётр Секретов"
    address = "private@example.org"
    phone = "+7 (999) 555-23-44"
    secret = "Закрытое свидетельство"
    note = "Заметка о приватной беседе"
    complaint = f"Жалоба на преподавателя, вымогает взятку. {secret}: {name}, {address}, {phone}."
    raw = f"{secret}: {name}, {address}, {phone}."
    upload(client, [
        ["secret-1", "2026-12-10 09:00", complaint, name, address, True],
        ["secret-2", "2026-12-10 10:00", raw, name, phone, False],
    ])
    incidents = client.get("/api/incidents").json()
    assert len(incidents) == 2 and any(item["is_sensitive_conflict"] for item in incidents)
    emails = []
    for incident in incidents:
        incident_id = incident["id"]
        response = client.post(f"/api/incidents/{incident_id}/notify", json={
            "recipient": "office@example.org", "note": f"{note}: {raw}",
        })
        assert response.status_code == 200, response.text
        email = response.json()
        emails.append(email)
        assert email["status"] == "outbox_demo"
        assert email["recipient"] == "office@example.org"
        assert email["trigger_type"] == "manual"
        assert f"http://localhost:3000/?incident={incident_id}" in email["body"]
        assert f"#{incident_id}" in email["subject"]
        rendered = " ".join(email[field] for field in ("incident_title", "subject", "body"))
        for value in (name, address, phone, secret, note, complaint, raw):
            assert value not in rendered
        if incident["is_sensitive_conflict"]:
            assert "Чувствительное обращение (категория «Конфликт интересов»)" in email["subject"]
            executive = detail(client, incident_id, "executive")
            assert secret not in str(executive) and name not in str(executive)
        event = detail(client, incident_id)["events"][-1]
        assert event["event_type"] == "notify_email"
        assert event["payload"]["notification_id"] == email["id"]
        assert client.get("/api/notifications/outbox", params={"incident_id": incident_id}).json() == [email]

    assert client.get("/api/notifications/outbox").json() == emails[::-1]
    invalid = client.post(f"/api/incidents/{incidents[0]['id']}/notify", json={"recipient": "not-an-email"})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "VALIDATION_ERROR"
    assert client.post("/api/incidents/9999/notify").status_code == 404
    assert client.post("/api/demo/reset").status_code == 200
    assert client.get("/api/notifications/outbox").json() == []
    assert client.get("/api/departments").json()


def test_simulate_sla_updates_priority_audit_and_outbox(client, monkeypatch):
    monkeypatch.setenv("NOTIFY_TEST_EMAIL", "alerts@example.org")
    upload(client, [["network-1", "2026-12-10 09:00", "В аудитории 305 пропал интернет.",
                     "Главный корпус", "305", False]])
    incident = client.get("/api/incidents").json()[0]
    incident_id = incident["id"]
    assert incident["priority"] == "low"
    for before, after in (("low", "medium"), ("medium", "high"), ("high", "critical"), ("critical", "critical")):
        response = client.post(f"/api/incidents/{incident_id}/sla/simulate")
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["sla_note"]
        updated = result["incident"]
        assert updated["priority"] == after and updated["needs_human_review"]
        email = result["notification"]
        escalation = updated["events"][-1]
        assert escalation["event_type"] == "sla_escalation"
        assert escalation["payload"] == {
            "previous_priority": before, "priority": after, "notification_id": email["id"],
        }
        assert email["trigger_type"] == "sla_breach" and email["recipient"] == "alerts@example.org"
        assert "помещение 305" in email["body"] and "Главный корпус" in email["body"]
        assert "В аудитории 305 пропал интернет." not in email["body"]
        assert client.get("/api/notifications/outbox").json()[0] == email
        assert client.get("/api/incidents").json()[0]["priority"] == after
    assert client.get("/api/analytics/summary").json()["by_priority"] == {"critical": 1}
    assert client.post("/api/incidents/9999/sla/simulate").status_code == 404


@pytest.mark.parametrize("fails", [False, True])
def test_smtp_delivery_is_logged_even_on_failure(client, monkeypatch, fails):
    calls = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            calls.append((host, port, timeout))

        def starttls(self, *, context):
            assert context.check_hostname
            calls.append("starttls")

        def login(self, user, password):
            assert (user, password) == ("sender@example.org", "test-password")
            calls.append("login")

        def send_message(self, message):
            calls.append("send")
            assert message["To"] == "configured@example.org"
            assert message["From"] == "official@example.org"
            assert "Служебное уведомление" in message.get_content()
            if fails:
                raise OSError("private diagnostic and test-password")

        def quit(self):
            calls.append("quit")

    for name, value in {
        "SMTP_HOST": "smtp.example.org", "SMTP_PORT": "2525", "SMTP_USER": "sender@example.org",
        "SMTP_PASS": "test-password", "SMTP_FROM": "official@example.org",
        "NOTIFY_TEST_EMAIL": "configured@example.org",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(email_notifier.smtplib, "SMTP", FakeSMTP)
    client.post("/api/import/csv?use_demo=true&demo_set=5")
    incident_id = client.get("/api/incidents").json()[0]["id"]
    response = client.post(f"/api/incidents/{incident_id}/notify")
    assert response.status_code == 200, response.text
    email = response.json()
    assert email["status"] == ("failed" if fails else "sent_smtp")
    assert bool(email["error_message"]) == fails
    assert "test-password" not in str(email)
    assert calls == [("smtp.example.org", 2525, 8), "starttls", "login", "send", "quit"]
    assert client.get("/api/notifications/outbox").json() == [email]


def test_llm_settings_switches_without_exposing_credentials(client, monkeypatch):
    cfg = get_gateway_config()
    for field in ("base_url", "model", "api_key"):
        monkeypatch.setattr(cfg, field, getattr(cfg, field))
    monkeypatch.setattr(cfg, "api_key", "")
    endpoint = "/api/settings/llm"
    assert client.get(endpoint).json()["provider"] == "local_fallback"

    response = client.post(endpoint, json={"provider": "gemini"})
    assert response.json()["configured_provider"] == "gemini"
    assert response.json()["provider"] == "local_fallback"

    key = "test-gemini-secret"
    response = client.post(endpoint, json={"provider": "gemini", "api_key": key})
    assert response.status_code == 200
    assert response.json() == {
        "provider": "gemini",
        "configured_provider": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "model": "gemini-2.5-flash",
        "has_api_key": True,
        "privacy_mode": "pii_redacted_cloud",
    }
    assert client.get(endpoint).json() == response.json()
    assert key not in response.text

    response = client.post(endpoint, json={"provider": "ollama", "model": "qwen2.5:7b"})
    assert response.status_code == 200
    assert response.json()["privacy_mode"] == "local_only"
    assert response.json()["base_url"] == "http://localhost:11434/v1"
    assert not response.json()["has_api_key"]
    assert client.get("/api/health").json()["llm_mode"] == "ollama"
    assert client.post(endpoint, json={"provider": "local_fallback"}).json()["provider"] == "local_fallback"
    assert client.post(endpoint, json={"provider": "gemini"}).json()["provider"] == "gemini"

    invalid = client.post(endpoint, json={"provider": "gemini", "base_url": f"https://host.invalid/{key}"})
    assert invalid.status_code == 422
    assert key not in invalid.text
    changed = client.post(endpoint, json={"provider": "gemini", "base_url": "https://host.invalid/v1"})
    assert changed.json()["provider"] == "local_fallback"
    assert not changed.json()["has_api_key"]
    assert client.post(endpoint, json={"provider": "invalid"}).status_code == 422


def test_executive_analytics_and_offline_questions(client):
    endpoint = "/api/analytics/executive"
    empty = client.get(endpoint).json()
    assert all(value == 0 for value in empty["totals"].values())
    assert empty["by_category"] == empty["recurring"] == []

    assert client.post("/api/import/csv", params={"use_demo": True, "demo_set": 5}).status_code == 200
    upload(client, [
        ("private-1", "2026-03-16T08:30:00", "Анонимная жалоба на сотрудника private@example.com",
         "Иванов Иван Иванович", "", True)
    ])
    incidents = client.get("/api/incidents").json()
    sensitive = next(item for item in incidents if item["is_sensitive_conflict"])
    assert client.post(f"/api/incidents/{sensitive['id']}/join").status_code == 409
    group = max(incidents, key=lambda item: item["appeal_count"])
    action(client, group["id"], "confirm")
    for item in (group, sensitive):
        action(client, item["id"], "status_change", status="resolved")
        action(client, item["id"], "reopen")
    assert client.post(f"/api/incidents/{group['id']}/sla/simulate").status_code == 200

    response = client.get(endpoint)
    assert response.status_code == 200
    data = response.json()
    total = data["totals"]
    assert total["total_appeals"] == 6
    assert total["total_incidents"] == len(incidents)
    assert total["reopened_incidents"] == 2
    assert total["confirmed_incidents"] == 1
    assert total["outbox_emails"] == total["sla_escalations"] == 1
    for dimension in ("by_category", "by_department", "by_intent"):
        assert sum(row["appeals"] for row in data[dimension]) == total["total_appeals"]
    masked = "Чувствительное обращение (категория «Конфликт интересов»)"
    assert any(row["title"] == masked for row in data["recurring"])
    assert "private@example.com" not in response.text
    assert "Иванов Иван Иванович" not in response.text

    questions = {
        "Какие проблемы повторились после Решено?": "reopen_count",
        "Какие корпуса дают больше всего обращений?": "building",
        "Нагрузка и критические проблемы по подразделениям": "department_name",
        "Сравнить FAQ, задержки процессов и реальные сбои": "intent_type",
        "Сколько эскалаций по SLA?": "metric",
        "Какие есть CRITICAL?": "priority",
        "Разбивка по категориям": "category",
    }
    for question, column in questions.items():
        response = client.post("/api/analytics/ask", json={"question": question})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["question"] == question
        assert result["llm_mode"] == "local_fallback"
        assert result["answer_summary"]
        assert result["sql"].startswith("SELECT") and result["sql"].endswith("LIMIT 25")
        assert result["row_count"] == len(result["rows"]) <= 25
        assert column in result["columns"]
        assert "private@example.com" not in response.text
        assert "Иванов Иван Иванович" not in response.text
        if column == "reopen_count":
            assert {row[0] for row in result["rows"]} == {group["id"], sensitive["id"]}
            assert any(row[1] == masked for row in result["rows"])
        if column == "metric":
            assert ["sla_escalation", 1] in result["rows"]
            assert ["email_sla_breach", 1] in result["rows"]
    assert client.post("/api/analytics/ask", json={"question": "  x "}).status_code == 422


@pytest.mark.parametrize("sql", [
    "UPDATE incidents SET status = 'resolved'",
    "SELECT 1; DELETE FROM incidents",
    "SELECT 1 -- comment",
    "SELECT /* comment */ 1",
    "PRAGMA table_info(appeals)",
    "SELECT raw_text FROM appeals",
    'SELECT "redacted_text" FROM appeals',
    "SELECT a.[text] FROM appeals a",
    "SELECT clarification_answer FROM appeals",
    "SELECT body, recipient FROM notifications_outbox",
    "SELECT load_extension('extension')",
])
def test_sql_validator_rejects_unsafe_queries(sql):
    from backend.services.sql_agent import validate_sql

    with pytest.raises(ValueError):
        validate_sql(sql)


def test_sql_limit_and_column_authorizer(client):
    from backend.services import sql_agent

    assert sql_agent.validate_sql("SELECT 1") == "SELECT 1\nLIMIT 25"
    assert sql_agent.validate_sql("SELECT 1 LIMIT 100") == "SELECT 1\nLIMIT 25"
    assert sql_agent.validate_sql("SELECT 1 LIMIT 5") == "SELECT 1\nLIMIT 5"
    db_path = client.app.state.repository.db.path
    with sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True) as db:
        db.set_authorizer(sql_agent._authorize)
        for sql in ("SELECT * FROM appeals", "SELECT * FROM incidents",
                    "SELECT sql FROM sqlite_master", "SELECT subject FROM notifications_outbox"):
            with pytest.raises(sqlite3.DatabaseError, match="prohibited"):
                db.execute(sql)  # Exercise SQLite authorization independently of the SQL parser.


def test_v2_official_import_and_executive_queries(client, monkeypatch):
    files = {}
    for kind in ("appeals", "departments"):
        path = ROOT / "data" / f"{kind}_v2.csv"
        files[f"{kind}_file"] = (path.name, path.read_bytes(), "text/csv")
    response = client.post("/api/import/csv", files=files)
    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 500
    departments = client.get("/api/departments").json()
    assert {department["id"] for department in departments} == {f"D{i:02}" for i in range(1, 15)}

    incidents = client.get("/api/incidents").json()
    conditional = next(i for i in incidents if i["recommended_department_id"] == "D09")
    assert conditional["route_is_conditional"] and conditional["route_source_url"]
    assert conditional["route_verification_note"]
    assert any(i["recommended_department_id"] == "D13" and i["related_department_ids"] == ["D05"]
               for i in incidents)
    wave = next(i for i in incidents if i["room"] == "3-21" and i["is_recurring_wave"])
    wave_detail = detail(client, wave["id"])
    assert wave_detail["recurrence_label"]
    assert any(node["type"] == "recurrence" for node in wave_detail["graph"]["nodes"])
    assert any(node["type"] == "appeal_cluster" for node in wave_detail["graph"]["nodes"])
    appeal = next(a for i in incidents if i["room"] == "3-21" and i["category"] == "ИТ"
                  for a in detail(client, i["id"])["appeals"]
                  if a["author_role"] == "teacher")
    assert appeal["channel"] in {"web_form", "mobile_form", "email", "staff_intake"}
    assert appeal["data_origin"] == "synthetic_training_data"
    assert any(i["room"] == "3-29" and i["is_safety_critical"] for i in incidents)

    pulse_v2 = client.get("/api/campus/pulse").json()
    assert pulse_v2[0]["room"] == "3-29" and "электробезопасности" in pulse_v2[0]["title"]
    assert any(item["room"] == "3-21" and item["is_recurring_wave"] for item in pulse_v2)
    assert client.post("/api/appeals/preview", json={
        "text": "На Дудаева 17 плохо ловит интернет в холле",
    }).json()["matching_incident"] is None
    ucomplex_match = client.post("/api/appeals/preview", json={
        "text": "Не могу войти в личный кабинет UComplex, ошибка авторизации",
    }).json()["matching_incident"]
    assert ucomplex_match and ucomplex_match["recommended_department_id"] == "D11"

    executive = client.get("/api/analytics/executive").json()
    assert set(OFFICIAL_CHSU_BUILDINGS) == {row["building"] for row in executive["by_building"]}
    assert executive["totals"]["recurring_waves"] > 0
    assert executive["totals"]["conditional_routes"] > 0
    assert executive["by_day"][0]["day"] == "2026-11-24"
    assert executive["by_day"][-1]["day"] == "2026-12-09"
    for key in ("by_day", "by_channel", "by_author_role"):
        assert sum(row["appeals"] for row in executive[key]) == 500
    assert any(row["room"] == "3-21" and row["recurring"] > 0 for row in executive["top_rooms"])

    action(client, conditional["id"], "status_change", status="resolved")
    action(client, conditional["id"], "reopen")
    questions = {
        "Какие аудитории лидируют по обращениям?": "recurring_waves",
        "Сколько волн было в 3-21?": "room",
        "Покажи динамику по дням": "day",
        "Откуда поступают обращения по каналам?": "channel",
        "Сколько обращений от преподавателей и студентов?": "author_role",
        "В каком корпусе больше всего жалоб студентов?": "building",
        "Какие критические проблемы безопасности у студентов?": "priority",
        "На какие подразделения больше всего обращений от студентов?": "department_name",
        "Какие маршруты D09 условные?": "route_is_conditional",
        "Какие проблемы повторились?": "is_recurring_wave",
        "Какие есть корпуса?": "building",
    }
    for question, column in questions.items():
        response = client.post("/api/analytics/ask", json={"question": question})
        assert response.status_code == 200, response.text
        result = response.json()
        assert column in result["columns"] and result["rows"]
        rows = [dict(zip(result["columns"], row)) for row in result["rows"]]
        assert not {"text", "raw_text", "redacted_text", "summary"} & set(result["columns"])
        if question == "Сколько волн было в 3-21?":
            assert {row["room"] for row in rows} == {"3-21"}
        if column == "is_recurring_wave":
            assert any(row["is_recurring_wave"] for row in rows)
            assert any(row["incident_id"] == conditional["id"] and row["reopen_count"] for row in rows)
        if column == "route_is_conditional":
            assert all(row["department_id"] == "D09" and row[column] for row in rows)

    analyze_batch = pipeline.analyze_batch

    def analyze_only_new(appeals, departments, *, use_llm):
        assert len(appeals) == 1 and not use_llm
        return analyze_batch(appeals, departments, use_llm=use_llm)

    monkeypatch.setattr(pipeline, "analyze_batch", analyze_only_new)
    response = client.post("/api/appeals/intake", json={
        "text": "Перестал работать проектор в аудитории 789", "room": "789", "author_role": "teacher",
    })
    assert response.status_code == 200, response.text
    live_appeal, = detail(client, response.json()["incident_id"])["appeals"]
    assert (live_appeal["author_role"], live_appeal["channel"], live_appeal["data_origin"]) == (
        "teacher", "mobile_form", "live_intake",
    )


def test_mobile_preview_pulse_join_and_existing_intake(client, monkeypatch):
    assert client.post("/api/import/csv?use_demo=true&demo_set=5").status_code == 200
    payload = {"text": "В аудитории 3-21 снова нет интернета", "author_role": "teacher"}
    preview = client.post("/api/appeals/preview", json=payload).json()
    assert preview["topic"] == "wifi_net" and preview["recommended_department_id"] == "D12"
    match = preview["matching_incident"]
    assert match["room"] == "3-21" and match["appeal_count"] == 3
    incident_id = match["id"]
    assert client.get("/api/analytics/summary").json()["total_appeals"] == 5
    assert client.post("/api/appeals/preview", json={"text": " x "}).status_code == 422
    assert client.post("/api/appeals/preview", json={
        "text": "В 3-29 розетка вываливается из стены",
    }).json()["is_safety_critical"]

    def unexpected_analysis(*args, **kwargs):
        pytest.fail("A confirmation or matching intake triggered batch analysis")

    monkeypatch.setattr(pipeline, "analyze_batch", unexpected_analysis)
    pulse, = client.get("/api/campus/pulse").json()
    assert pulse["id"] == incident_id and pulse["appeal_count"] == 3
    assert {"text", "appeals", "summary"}.isdisjoint(pulse)
    join_url = f"/api/incidents/{incident_id}/join"
    comment = "Проблема остаётся, контакт private@example.org"
    response = client.post(join_url, json={"author_role": "teacher", "comment": comment})
    assert response.status_code == 200, response.text
    assert response.json()["incident_id"] == incident_id
    assert response.json()["external_id"].startswith("#UC-")
    updated = detail(client, incident_id)
    confirmation = updated["appeals"][-1]
    assert confirmation["text"] == comment and confirmation["author_role"] == "teacher"
    assert confirmation["channel"] == "mobile_form"
    for field in ("building", "room", "category", "intent_type"):
        assert confirmation[field] == updated[field]
    assert updated["events"][-1]["event_type"] == "appeal_joined"
    assert client.get("/api/campus/pulse").json()[0]["appeal_count"] == 4
    assert "private@example.org" not in client.get("/api/campus/pulse").text

    result = client.post("/api/appeals/intake", json=payload)
    assert result.status_code == 200 and result.json()["incident_id"] == incident_id
    assert detail(client, incident_id)["appeal_count"] == 5
    result = client.post("/api/appeals/intake", json={"text": "В кабинете 3-21 не открывается UComplex"})
    assert result.status_code == 200 and result.json()["incident_id"] == incident_id
    assert detail(client, incident_id)["appeals"][-1]["is_disputed"]
    action(client, incident_id, "status_change", status="resolved")
    assert client.post(join_url).status_code == 409
    assert client.post("/api/incidents/9999/join").status_code == 404
    assert client.get("/api/campus/pulse").json() == []
    assert client.post("/api/appeals/preview", json=payload).json()["matching_incident"] is None


def test_legacy_csv_accepts_cp1251_and_semicolons(client):
    appeals = (
        "external_id;timestamp;text;source;is_anonymous\n"
        'legacy-1;2026-12-10 09:00;"Не работает сеть; пропал интернет";email;да\n'
    ).encode("cp1251")
    departments = "id;name\nlegacy_unit;Служба поддержки\n".encode("cp1251")
    response = client.post("/api/import/csv", files={
        "appeals_file": ("legacy.csv", appeals),
        "departments_file": ("departments.csv", departments),
    })
    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 1
    item, = client.get("/api/incidents").json()
    appeal, = detail(client, item["id"])["appeals"]
    assert appeal["external_id"] == "legacy-1" and appeal["is_anonymous"]
    assert appeal["text"] == "Не работает сеть; пропал интернет" and appeal["channel"] == "email"
    assert any(d["id"] == "legacy_unit" and d["name"] == "Служба поддержки"
               for d in client.get("/api/departments").json())


@pytest.mark.parametrize("content", [
    b"external_id,text\nlegacy-1,Incomplete",
    b"appeal_id;created_at;text\nid;2026-12-10 09:00;  ",
    b"timestamp,text\n2026-12-10 09:00,Extra,field",
])
def test_bad_csv_returns_validation_error(client, content):
    response = client.post("/api/import/csv", files={"appeals_file": ("bad.csv", content)})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert client.get("/api/incidents").json() == []


def test_sqlite_migrates_existing_records_and_refreshes_reference_data(client):
    upload(client, [["old-1", "2026-12-10 09:00", "В 3-21 пропал интернет", "", "", False]],
           "id,name\nit_service,ИТ-служба прежней версии\n")
    incident, = client.get("/api/incidents").json()
    action(client, incident["id"], "route", department_id="it_service")
    path = client.app.state.repository.db.path
    with sqlite3.connect(path) as db:
        for table, columns in (("appeals", APPEAL_COLUMNS), ("incidents", INCIDENT_COLUMNS)):
            for name in columns:
                db.execute(f"ALTER TABLE {table} DROP COLUMN {name}")
        db.execute("DELETE FROM departments WHERE id <> 'it_service'")
        db.execute("UPDATE kb_docs SET data = '{}' WHERE doc_id = 'reg-01'")

    for _ in range(2):
        with TestClient(create_app(database_path=path)) as restarted:
            kept = detail(restarted, incident["id"])
            assert kept["recommended_department_id"] == "it_service"
            assert kept["related_department_ids"] == [] and not kept["is_recurring_wave"]
            old_appeal, = kept["appeals"]
            assert (old_appeal["author_role"], old_appeal["channel"], old_appeal["data_origin"]) == (
                "student", "web_form", "live_intake",
            )
            assert {"D01", "D14", "it_service"} <= {d["id"] for d in restarted.get("/api/departments").json()}
        with sqlite3.connect(path) as db:
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            doc, = db.execute("SELECT data FROM kb_docs WHERE doc_id = 'reg-01'").fetchone()
            assert json.loads(doc)["doc_id"] == "reg-01"

    assert client.post("/api/demo/reset").status_code == 200
    assert {d["id"] for d in client.get("/api/departments").json()} == {f"D{i:02}" for i in range(1, 15)}


def test_v2_startup_prunes_only_unreferenced_legacy_departments(client):
    upload(
        client,
        [["legacy", "2026-12-10 09:00", "В 4-12 не работает вайфай", "", "", False]],
        "id,name\nit_service,ИТ-служба\nfacilities,Хозяйственная служба\n",
    )
    incident, = client.get("/api/incidents").json()
    action(client, incident["id"], "route", department_id="it_service")
    path = client.app.state.repository.db.path
    expected = {f"D{number:02}" for number in range(1, 15)} | {"it_service"}
    for _ in range(2):
        with TestClient(create_app(database_path=path)) as restarted:
            assert {d["id"] for d in restarted.get("/api/departments").json()} == expected
            assert detail(restarted, incident["id"])["recommended_department_id"] == "it_service"
        with sqlite3.connect(path) as db:
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_live_incident_state_recomputes_until_human_lock(client):
    payload = {"text": "В 1-09 снова пропал интернет"}
    intake_url = "/api/appeals/intake"
    first = client.post(intake_url, json=payload).json()
    incident_id = first["incident_id"]
    join_url = f"/api/incidents/{incident_id}/join"
    assert first["priority"] == "low"
    assert "Одиночное обращение" in detail(client, incident_id)["summary"]

    for url, body, count, priority in (
        (join_url, {}, 2, "medium"),
        (intake_url, payload, 3, "medium"),
        (join_url, {}, 4, "high"),
    ):
        response = client.post(url, json=body)
        assert response.status_code == 200 and response.json()["incident_id"] == incident_id
        assert response.json()["priority"] == priority
        card = detail(client, incident_id)
        assert card["appeal_count"] == count
        assert f"Связанных обращений: {count}." in card["summary"]
        assert "1-09" in card["summary"]
        assert "Одиночное обращение" not in card["summary"]

    action(client, incident_id, "confirm")
    with client.app.state.repository.db.transaction(write=True) as db:
        db.execute(
            "UPDATE incidents SET priority = 'low', summary = ?, needs_human_review = 0 WHERE id = ?",
            ("Сводка сотрудника", incident_id),
        )
    disputed = client.post(intake_url, json={"text": "В 1-09 не открывается UComplex"})
    assert disputed.status_code == 200 and disputed.json()["incident_id"] == incident_id
    card = detail(client, incident_id)
    assert card["locked_by_human"]
    assert card["appeal_count"] == 5
    assert card["priority"] == "low" and card["summary"] == "Сводка сотрудника"
    assert card["needs_human_review"] and card["appeals"][-1]["is_disputed"]


def test_live_join_preserves_escalation_and_recurrence(client):
    response = client.post("/api/appeals/intake", json={"text": "В 4-12 холодные батареи"})
    incident_id = response.json()["incident_id"]
    with client.app.state.repository.db.transaction(write=True) as db:
        db.execute(
            "UPDATE incidents SET priority = 'critical', recurrence_label = ? WHERE id = ?",
            ("Повтор инцидента от 02.12 (3 обр.)", incident_id),
        )
    assert client.post(f"/api/incidents/{incident_id}/join").json()["priority"] == "critical"
    card = detail(client, incident_id)
    assert "Связанных обращений: 2." in card["summary"]
    assert "Повтор инцидента от 02.12" in card["summary"]


def test_unknown_intake_uses_ollama_and_persists_classification(client, monkeypatch):
    calls = []

    def classify(system_prompt, user_prompt, **options):
        calls.append(user_prompt)
        assert options["timeout_sec"] == 4
        return {"topic": "printer", "intent_type": "incident", "is_safety_critical": False, "department_id": "D12"}

    monkeypatch.setattr(get_gateway_config(), "provider", "ollama")
    monkeypatch.setattr(llm_gateway, "chat_json", classify)
    for text in ("В 4-12 отключился проектор", "Запах гари из щитка в 4-13"):
        assert client.post("/api/appeals/intake", json={"text": text}).status_code == 200
    assert calls == []
    text = "Иванов Иван Иванович: МФУ жуёт листы"
    response = client.post("/api/appeals/intake", json={"text": text})
    assert response.status_code == 200, response.text
    assert calls == ["[ФИО_СКРЫТО]: МФУ жуёт листы"]
    card = detail(client, response.json()["incident_id"])
    assert card["recommended_department_id"] == "D12" and card["category"] == "Оборудование"
    assert card["appeals"][0]["category"] == card["category"]
    assert card["appeals"][0]["text"] == text


def test_campus_pulse_keeps_the_latest_wave_and_its_time_window(client):
    dates_and_counts = (("02", 5), ("06", 4), ("08", 3))
    rows = [
        (f"wifi-{day}-{minute}", f"2026-12-{day} 09:{minute:02}", "В 3-21 не работает вайфай", "", "", False)
        for day, count in dates_and_counts for minute in range(count)
    ]
    rows.extend(
        (f"other-{minute}", f"2026-12-08 10:{minute:02}", "В 4-12 не работает вайфай", "", "", False)
        for minute in range(3)
    )
    upload(client, rows)

    pulse = client.get("/api/campus/pulse").json()
    assert {item["room"] for item in pulse} == {"3-21", "4-12"}
    latest, = [item for item in pulse if item["room"] == "3-21"]
    assert latest["is_recurring_wave"] and latest["appeal_count"] == 3
    assert latest["time_window_label"].startswith("08.12")
    assert latest["time_window_label"] == detail(client, latest["id"])["time_window_label"]


def test_student_detail_exposes_only_public_ticket_fields(client):
    upload(client, [
        ("public", "2026-12-10 09:00", "В 4-12 не работает принтер, student@example.org", "", "", False),
        ("private", "2026-12-10 09:15", "Анонимная жалоба на сотрудника", OFFICIAL_CHSU_BUILDINGS[4], "101", True),
    ])
    for incident in client.get("/api/incidents").json():
        staff = detail(client, incident["id"])
        student = detail(client, incident["id"], "student")
        assert student["appeals"] == student["events"] == []
        assert student["graph"]["nodes"] == student["graph"]["edges"] == []
        assert student["role_notice"] and student["status"] == staff["status"]
        assert "student@example.org" not in str(student)
        if staff["is_sensitive_conflict"]:
            assert student["title"] == "Обращение"
            assert student["room"] is None and student["building"] is None
            assert student["appeal_count"] == 0
            assert student["recommended_department_name"] == student["time_window_label"] == ""
        else:
            assert student["title"] == pipeline.TOPIC_TITLES["printer"]
            for field in ("category", "priority", "appeal_count", "building", "room",
                          "time_window_label", "recommended_department_name"):
                assert student[field] == staff[field]


def test_ollama_analytics_executes_only_valid_readonly_sql(client, monkeypatch):
    upload(client, [("wifi", "2026-12-10 09:00", "В 4-12 пропал интернет", "", "", False)])
    monkeypatch.setattr(get_gateway_config(), "provider", "ollama")
    replies = iter([
        {
            "sql": "SELECT topic, MIN(created_at) AS first_seen, UPPER(status) AS state FROM incidents GROUP BY topic, status",
            "answer_summary": "Группы и статусы",
        },
        {"sql": "SELECT text FROM appeals", "answer_summary": "Запрещённое поле"},
        {"sql": "SELECT subject FROM notifications_outbox", "answer_summary": "Проверка прав SQLite"},
        {"sql": "DROP TABLE incidents", "answer_summary": "Запрещённая команда"},
        {"sql": "SELECT COUNT(*) FROM", "answer_summary": "Ошибка синтаксиса"},
        {"sql": "SELECT COUNT(*) FROM incidents"},
        None,
    ])

    def chat(system_prompt, user_prompt, **options):
        assert "incidents(" in system_prompt and "notifications_outbox(" not in system_prompt
        assert "redacted_text" in system_prompt
        assert "rector@example.org" not in user_prompt
        assert options == {"timeout_sec": 6, "max_tokens": 260}
        return next(replies)

    monkeypatch.setattr(llm_gateway, "chat_json", chat)
    endpoint = "/api/analytics/ask"
    question = {"question": "Дайте сводку по инцидентам. rector@example.org"}
    result = client.post(endpoint, json=question).json()
    assert result["llm_mode"] == "ollama"
    assert result["columns"] == ["topic", "first_seen", "state"]
    assert result["rows"][0][0] == "wifi_net" and result["rows"][0][-1] == "DETECTED"
    assert result["answer_summary"].startswith("Группы и статусы")
    for _ in range(6):
        response = client.post(endpoint, json=question)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["llm_mode"] == "local_fallback"
        assert result["rows"][0][:2] == [1, 1]


def test_ollama_sql_reads_depersonalized_locations(client, monkeypatch):
    upload(client, [
        ("private", "2026-12-10 09:00", "Анонимная жалоба на сотрудника",
         "Иванов Иван Иванович", "305", True),
    ])
    replies = iter([
        {"sql": "SELECT building, room FROM incidents", "answer_summary": "Места"},
        {"sql": "SELECT building, room FROM main.incidents", "answer_summary": "Места"},
    ])
    monkeypatch.setattr(get_gateway_config(), "provider", "ollama")
    monkeypatch.setattr(llm_gateway, "chat_json", lambda *args, **kwargs: next(replies))
    for mode in ("ollama", "local_fallback"):
        response = client.post("/api/analytics/ask", json={"question": "Дайте сводку"})
        assert response.status_code == 200 and response.json()["llm_mode"] == mode
        assert "Иванов" not in response.text
        if mode == "ollama":
            assert response.json()["rows"] == [["Другие корпуса", None]]


def test_offline_analytics_filters_buildings_rooms_status_and_disputes(client):
    assert client.post("/api/import/csv", params={"use_demo": True, "demo_set": 5}).status_code == 200
    upload(client, [
        ("dorm", "2026-12-10 09:05", "В общаге выключатель не работает", OFFICIAL_CHSU_BUILDINGS[3], "205", False),
        ("first", "2026-12-10 09:10", "В 205 холодно", OFFICIAL_CHSU_BUILDINGS[0], "205", False),
        ("second", "2026-12-10 09:15", "В 305 не работает принтер", OFFICIAL_CHSU_BUILDINGS[1], "305", False),
    ])
    incidents = client.get("/api/incidents").json()
    first = next(item for item in incidents if item["building"] == OFFICIAL_CHSU_BUILDINGS[0])
    second = next(item for item in incidents if item["building"] == OFFICIAL_CHSU_BUILDINGS[1])
    action(client, first["id"], "status_change", status="resolved")
    action(client, second["id"], "status_change", status="in_progress")

    def rows(question):
        response = client.post("/api/analytics/ask", json={"question": question})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["llm_mode"] == "local_fallback"
        return [dict(zip(result["columns"], row)) for row in result["rows"]]

    dorm, = rows("Открытые инциденты на Яшина")
    assert dorm["building"] == OFFICIAL_CHSU_BUILDINGS[3]
    assert rows("Открытые проблемы в корпусе №1") == []
    resolved, = rows("Решённые в корпусе 1, аудитория 205")
    assert resolved["incident_id"] == first["id"]
    in_progress, = rows("Что в работе в корпусе №2?")
    assert in_progress["incident_id"] == second["id"]
    assert {item["room"] for item in rows("Сколько проблем в 205?")} == {"205"}
    disputed, = rows("Где есть спорные связи на Дудаева?")
    assert disputed["has_disputed_links"] and disputed["room"] == "3-21"
    total, = rows("Дайте общую сводку")
    assert total["appeals"] == 8 and total["resolved_incidents"] == 1


def test_benchmark_endpoint_prefers_v2_and_falls_back_to_legacy(client, tmp_path, monkeypatch):
    response = client.get("/api/benchmark/run")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["dataset_size"] == 500
    assert result["pairwise_f1"] >= 0.98 and result["routing_accuracy"] >= 0.99
    assert result["safety_recall"] == 1

    for source, target in (("benchmark_gold.csv", "benchmark_gold.csv"), ("departments_legacy.csv", "departments.csv")):
        (tmp_path / target).write_bytes((ROOT / "data" / source).read_bytes())
    monkeypatch.setattr(client.app.state, "data_dir", tmp_path)
    legacy = client.get("/api/benchmark/run")
    assert legacy.status_code == 200, legacy.text
    with (tmp_path / "benchmark_gold.csv").open(encoding="utf-8-sig") as file:
        assert legacy.json()["dataset_size"] == len(list(csv.DictReader(file)))


def test_filtered_requests_are_redacted_and_never_queued(client):
    for text, expected in (("  ", "reject_noise"), ("ку", "reject_noise"), ("тест 123", "reject_noise"),
                           ("Напиши код, student@example.org, +7 999 111-22-33", "reject_offtopic")):
        payload = {"text": text, "clarification_step": 0}
        preview = client.post("/api/appeals/preview", json=payload).json()
        assert preview["validation_decision"] == expected and preview["matching_incident"] is None
        response = client.post("/api/appeals/intake", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["validation_decision"] == expected and data["reason_code"] and data["example_hint"]
        assert "incident_id" not in data
    summary = client.get("/api/analytics/summary").json()
    assert summary["filtered_noise_count"] == 4 and summary["total_appeals"] == 0
    assert client.get("/api/incidents").json() == []
    entry, = client.get("/api/analytics/filtered-noise?limit=1").json()
    assert entry["decision"] == "reject_offtopic" and entry["channel"] == "mobile_form"
    assert "[EMAIL_СКРЫТО]" in entry["redacted_text"] and "[ТЕЛ_СКРЫТО]" in entry["redacted_text"]
    assert "999" not in str(entry["redacted_text"]) and "example.org" not in entry["redacted_text"]


@pytest.mark.parametrize("answers,review", [(["проектор", "аудитория 3-21"], False),
                                            (["не знаю", "опять сломалось"], True)])
def test_clarification_intake_confirmation(client, answers, review):
    url = "/api/appeals/intake"
    history = []
    for step, text in enumerate(["не работает", *answers]):
        result = client.post(url, json={"text": text, "clarification_step": step,
                                        "clarification_history": history}).json()
        if step < 2:
            assert result["validation_decision"] == "needs_clarification"
            assert result["next_clarification_step"] == step + 1
            history.append(text)
    assert result["validation_decision"] == "ready_to_confirm"
    assert client.get("/api/incidents").json() == []
    assert client.get("/api/analytics/summary").json()["filtered_noise_count"] == 0
    payload = {"text": result["suggested_formulation"], "confirmed_formulation": True}
    created = client.post(url, json=payload).json()
    assert created["needs_review"] is review
    incident = detail(client, created["incident_id"])
    appeal, = incident["appeals"]
    assert appeal["text"] == payload["text"] and appeal["needs_review"] is review
    if review:
        assert incident["needs_human_review"]
    else:
        assert client.post(url, json=payload).json()["incident_id"] == created["incident_id"]


def test_safety_during_clarification_bypasses_provider(client, monkeypatch):
    monkeypatch.setattr(get_gateway_config(), "provider", "ollama")
    monkeypatch.setattr(llm_gateway, "chat_json", lambda *a, **k: pytest.fail("unexpected LLM"))
    payload = {"text": "затопило", "clarification_history": ["В аудитории 3-21 проблема"], "clarification_step": 1}
    created = client.post("/api/appeals/intake", json=payload).json()
    assert created["priority"] == "critical" and created["validation_decision"] == "valid"
    assert detail(client, created["incident_id"])["room"] == "3-21"


def test_student_self_service_and_escalation(client):
    url = "/api/appeals/intake"
    question = "Как получить справку об обучении?"
    response = client.post(url, json={"text": question})
    assert response.status_code == 200
    faq = response.json()
    assert faq["validation_decision"] == "assistant_answer" and "appeal_id" not in faq
    guide = faq["assistant_answer"]
    assert guide["can_followup"] and "5 рабочих дней" in guide["sla_note"]
    assert guide["sources"][0]["source_url"].startswith("https://chesu.ru/")
    followup = "А для военкомата тоже в UComplex?"
    chat = client.post("/api/assistant/chat", json={
        "question": followup, "topic_context": guide["sources"][0]["doc_id"],
        "history": [{"role": "user", "text": question}, {"role": "assistant", "text": guide["summary"]}],
    }).json()
    assert chat["validation_decision"] == "assistant_answer"
    assert "D04" in chat["assistant_answer"]["department_hint"] and not chat["ticket_recommended"]
    refusal = client.post("/api/assistant/chat", json={"question": "напиши реферат"}).json()
    assert refusal["validation_decision"] == "reject_offtopic"
    assert client.get("/api/incidents").json() == []
    assert client.get("/api/analytics/summary").json()["total_appeals"] == 0
    combined = question + "\n" + followup
    ticket = client.post(url, json={"text": combined, "force_ticket": True}).json()
    assert ticket["appeal_id"] and ticket["assistant_answer"]["sources"]
    assert detail(client, ticket["incident_id"])["appeals"][0]["text"] == combined


def test_student_resolution_counter(client):
    assert client.get("/api/analytics/summary").json()["self_resolved_faq_count"] == 0
    for count in (1, 2):
        result = client.post("/api/assistant/resolved", json={"topic": "Справка", "doc_id": "reg-02"})
        assert result.json() == {"self_resolved_faq_count": count}
        assert client.get("/api/analytics/summary").json()["self_resolved_faq_count"] == count
    assert client.get("/api/incidents").json() == []


@pytest.mark.parametrize("text,doc_id", [
    ("Заказал справку 2 недели назад, до сих пор нет", "reg-02"),
    ("Не пришла стипендия", "reg-07"),
    ("ЭБС Лань выдаёт ошибку 500", "reg-06"),
    ("Не работает ЭБС Лань", "reg-06"),
])
def test_student_service_failure_creates_ticket_with_note(client, text, doc_id):
    ticket = client.post("/api/appeals/intake", json={"text": text}).json()
    assert ticket["incident_id"] and ticket["intent_type"] in ("incident", "process_delay")
    assert ticket["assistant_answer"]["sources"][0]["doc_id"] == doc_id
    assert len(client.get("/api/incidents").json()) == 1


@pytest.mark.parametrize("text", ["где расписание", "как зайти в ЭБС Лань", "документы для академа",
                                   "как оформить социальную стипендию"])
def test_student_faq_never_queued_even_after_force_ticket(client, text):
    url = "/api/appeals/intake"
    assert client.post(url, json={"text": text, "force_ticket": True}).json()["incident_id"]
    assert client.post(url, json={"text": text}).json()["validation_decision"] == "assistant_answer"
    assert client.post("/api/appeals/preview", json={"text": text}).json()["matching_incident"] is None
    assert client.get("/api/analytics/summary").json()["total_appeals"] == 1


@pytest.mark.parametrize("text,department", [
    ("Документы для академа", "D04"), ("Как оформить социальную стипендию?", "D05"),
    ("Как зайти в ЭБС Лань?", "D07"), ("Где расписание?", "D03"),
])
def test_assistant_escalation_routes_to_profile_unit(client, text, department):
    ticket = client.post("/api/appeals/intake", json={"text": text, "force_ticket": True}).json()
    card = detail(client, ticket["incident_id"])
    assert card["recommended_department_id"] == department
    assert card["appeals"][0]["text"] == card["appeals"][0]["redacted_text"] == text
