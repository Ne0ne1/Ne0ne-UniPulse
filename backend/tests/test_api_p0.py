"""End-to-end smoke tests for the P0 API with an isolated SQLite database."""

import csv
import io
import sqlite3
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from backend.core import pipeline
from backend.core.llm_gateway import get_gateway_config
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
    assert first["imported"] > 0
    assert first["llm_mode"] == "local_fallback"
    duplicate = client.post("/api/import/csv?use_demo=true").json()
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
                db.execute(sql_agent.validate_sql(sql))
