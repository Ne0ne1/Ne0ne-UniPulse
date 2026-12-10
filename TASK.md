# TASK.md — Current Assignment for Codex

> Overwritten in place for every new task. Never duplicate into `TASK_01.md`, `TASK_02.md`, etc.

- **Task ID:** T04 (P1.2: Official Email SMTP+Outbox + Accelerated SLA Escalation + 3-Role Privacy Switch)
- **Recommended Reasoning Effort:** `medium`
- **Status:** `READY_FOR_CODEX`

## Objective
Implement P1.2 governance & institutional notification features for **UniPulse ЧГУ**:
1. **Official Email Notifications (SMTP + Outbox Preview, NO Telegram):** Depersonalized official email alerts sent via SMTP when configured (`SMTP_HOST/PORT/USER/PASS/FROM`, `NOTIFY_TEST_EMAIL`) and ALWAYS persisted to SQLite `notifications_outbox` (`sent_smtp` or `outbox_demo` offline fallback).
2. **Accelerated SLA Escalation Simulation:** 1-click SLA breach simulation on an incident that escalates priority, records `sla_escalation` in audit history, and dispatches an escalation email into the Outbox.
3. **3-Role Privacy Switch (`Студент` | `Сотрудник` | `Руководство`):** Wired to existing `GET /api/incidents/{id}?role=student|staff|executive`, clearly demonstrating privacy-by-design (e.g., hiding anonymous/sensitive conflict texts from `Руководство`, hiding other users' appeals from `Студент`).

## Allowed Scope (Files / Folders Codex May Touch)
- `backend/services/email_notifier.py` (create `backend/services/__init__.py` + `email_notifier.py`)
- `backend/db/database.py`
- `backend/db/repository.py`
- `backend/api/routes.py`
- `backend/tests/test_api_p0.py`
- `frontend/**`
- **DO NOT touch** `backend/core/**`, `data/**`, `STATE.md`, `AGENTS.md`, or `.gitignore`.
- **ZERO extra `.md` files:** Never create any new `.md` file anywhere in the repository.

## Backend Requirements
1. **SQLite Schema (`backend/db/database.py`):**
   - Add table `notifications_outbox`:
     `id INTEGER PRIMARY KEY, incident_id INTEGER NOT NULL REFERENCES incidents(id), channel TEXT NOT NULL DEFAULT 'email', recipient TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL, error_message TEXT, trigger_type TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))` + index on `(incident_id, id)`.
   - Clear `notifications_outbox` inside `Repository.reset_incidents()` before deleting `incidents`.
2. **Depersonalized Email Service (`backend/services/email_notifier.py`):**
   - Build clean Russian official email `subject` & `body` strictly WITHOUT any raw appeal texts, student names, emails, or phone numbers! Include only: incident `#id`, priority, category, depersonalized title (for `is_sensitive_conflict`, use generic `"Чувствительное обращение (категория «Конфликт интересов»)"`), location (`building`/`room`), appeal count, recommended department, recommended action, trigger note (e.g. SLA breach), and link `http://localhost:3000/?incident={id}`.
   - Read env vars from `.env.example`: `SMTP_HOST`, `SMTP_PORT` (default `587`), `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM` (default `unipulse-demo@chesu.local`), `NOTIFY_TEST_EMAIL`.
   - If `SMTP_USER` and `SMTP_PASS` are non-empty and recipient is present: try `smtplib.SMTP(host, port, timeout=8)` with `starttls()` + `login()` + `send_message()`. On success return `status="sent_smtp"`. On exception do NOT crash — return `status="failed"` (with `error_message`) so the UI still shows the email in Outbox!
   - If `SMTP_USER` or `SMTP_PASS` is empty (default offline mode): return `status="outbox_demo"` with zero network calls.
3. **Endpoints (`backend/api/routes.py` + `backend/db/repository.py`):**
   - `POST /api/incidents/{id}/notify` → payload `{recipient?: str, trigger_type: "manual"|"route"|"escalate"|"sla_breach" = "manual", note?: str}` → resolves recipient (`recipient` > `NOTIFY_TEST_EMAIL` > department `escalation_contact` > `"dekanat-demo@chesu.local"`), sends/records email, writes `notify_email` audit event, returns `OutboxEmailOut`.
   - `GET /api/notifications/outbox?incident_id=<optional>` → returns `list[OutboxEmailOut]` (`id, incident_id, incident_title, channel, recipient, subject, body, status, error_message, trigger_type, created_at`) ordered by `id DESC`.
   - `POST /api/incidents/{id}/sla/simulate` → escalates priority one tier (`low→medium→high→critical`), sets `needs_human_review=True`, writes `sla_escalation` audit event, dispatches escalation email to `escalation_contact` / `NOTIFY_TEST_EMAIL`, returns `{incident: IncidentDetail, notification: OutboxEmailOut, sla_note: str}`.
   - Also auto-log an outbox email (`trigger_type="route"` / `"escalate"`) when `action == "route"` or `action == "escalate"` runs in `Repository.action(...)` (safe offline because `outbox_demo` is pure SQLite).
4. **Tests (`backend/tests/test_api_p0.py`):**
   - Add pytest coverage verifying: depersonalization (no PII or raw confidential text leaks into Outbox email subject/body!), `POST /api/incidents/{id}/notify`, `GET /api/notifications/outbox`, `POST /api/incidents/{id}/sla/simulate`, and `reset_incidents()` clearing outbox.

## Frontend Requirements (`frontend/**`)
Keep all existing T01–T03 workflows and authentic mobile-first `Демо UComplex` untouched & working!
1. **3-Role Privacy Switch (`Студент` | `Сотрудник` | `Руководство`):**
   - Add a sleek segmented role switch in the Staff Workspace (top bar of workspace): `Сотрудник` (default) | `Руководство` | `Студент`.
   - Pass `role` to `GET /api/incidents/{id}?role=<role>` (update `api.incident(id, role, signal)`).
   - Display a clear privacy banner at the top of `IncidentCard` whenever `detail.role_notice` is present (and show an indicator in `Руководство` mode explaining that anonymous/sensitive conflict texts are hidden by backend, and in `Студент` mode that only status & category summary are shown).
   - Disable/hide staff-only mutation actions (`Подтвердить`, `Маршрутизировать`, `Объединить`, `Отделить`, `Email`, `SLA`) when viewing as `Руководство` or `Студент` so the role boundary is unmistakable!
2. **Official Email & Accelerated SLA Controls (`IncidentCard`, in `staff` role):**
   - **`Уведомить (Email)`** button → opens a compact modal with optional recipient input (pre-filled from department `escalation_contact` or default demo email), optional note, clear privacy notice *«Персональные данные и тексты обращений не включаются в письмо»*, submits `POST /api/incidents/{id}/notify`, shows toast + option to open Outbox!
   - **`Симуляция SLA`** button → calls `POST /api/incidents/{id}/sla/simulate`, immediately updates `detail` (priority escalated, audit log updated), KPI strip, queue, and Outbox count, with a toast explaining the accelerated SLA escalation + link to inspect the generated escalation email!
3. **Outbox Preview Modal (`Журнал Email` button with live badge count in the workspace toolbar):**
   - Fetches `GET /api/notifications/outbox` and displays all official outgoing emails newest-first: status badge (`Отправлено SMTP` in mint / `Демо Outbox` in petrol-surface / `Ошибка SMTP` in amber), `trigger_type` label (`Маршрутизация`, `Эскалация SLA`, `Ручная отправка`), recipient, subject, full depersonalized email body preview, timestamp, and `Открыть проблему →` jump button.
4. **Update `frontend/src/lib/labels.ts`:** Add Russian event labels for `notify_email` and `sla_escalation` so the Audit Trail displays them cleanly.

## Acceptance Criteria
- `.venv/bin/python -m pytest -v backend/tests/` passes all existing + new T04 tests.
- `cd frontend && npm run lint` and `cd frontend && npm run build` (or `--webpack` if sandbox blocks Turbopack port) exit with code 0.
- Switching roles on a sensitive/anonymous appeal (e.g. from `Демо 350`) visibly hides raw text in `Руководство` and hides appeals/graph in `Студент`.
- Clicking `Симуляция SLA` or `Уведомить (Email)` creates a depersonalized official email visible immediately in `Журнал Email (Outbox)`.
- Zero files touched outside Allowed Scope; zero new `.md` files created.

## Handoff (Codex Updates Only This Section — Max 5 Bullets)
- T04 implemented. SQLite Outbox records manual, route, escalation and simulated SLA emails, including offline and SMTP failure statuses.
- Workspace privacy previews, staff notification controls and Email journal are wired to the API. Free-form notes stay in staff audit history.
- Browser smoke passed for all three roles, email preview, SLA audit, incident deep links and the mobile UComplex #002 clarification.
- Verify with `.venv/bin/python -m pytest -v backend/tests/` (15 passed) and `cd frontend && npm run lint && npm run build` (passed).
- SMTP success and failure were tested with a stub. Live delivery requires configured credentials and a test mailbox.
