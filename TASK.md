# TASK.md — Current Assignment for Codex

> Overwritten in place for every new task. Never duplicate into `TASK_01.md`, `TASK_02.md`, etc.

- **Task ID:** T05 (FINAL P1.3: Executive Dashboard + SQL AI Agent + Benchmark Tab + LLM Provider Switch)
- **Recommended Reasoning Effort:** `medium`
- **Status:** `DONE`

## Objective
Complete the final **P1.3** management & verification suite for **UniPulse ЧГУ**:
1. **Executive Dashboard (`Дашборд и ИИ-Аналитик`)** with `recharts` analytics (categories, departments, buildings, intent split, recurring/reopened incidents) + a safe **Read-Only SQL AI Agent** (*«Какие проблемы повторились после Решено?»*) that works 100% offline and shows the executed SQL + table.
2. **Benchmark Tab (`Бенчмарк`)** wired to existing `GET /api/benchmark/run` showing real Precision, Recall, F1, Safety Recall, Routing Accuracy, False Merges, Time Saved, and Hard Cases pass/fail table.
3. **LLM Provider Switch (`Локальный ИИ` ↔ `Gemini` ↔ `Ollama`)** wired to `backend.core.llm_gateway.get_gateway_config()`, demonstrating zero vendor lock-in and data sovereignty right from the header.

## Allowed Scope (Files / Folders Codex May Touch)
- `backend/services/sql_agent.py` (create)
- `backend/api/routes.py`
- `backend/db/repository.py`
- `backend/tests/test_api_p0.py`
- `frontend/**` (may install `recharts` in `frontend/package.json`)
- **DO NOT touch** `backend/core/**`, `data/**`, `STATE.md`, `AGENTS.md`, or `.gitignore`.
- **ZERO extra `.md` files:** Never create any new `.md` file anywhere in the repository.

## Backend Requirements
1. **LLM Provider Settings (`backend/api/routes.py`):**
   - `GET /api/settings/llm` → returns `get_gateway_config().to_public_dict()` (`{provider, configured_provider, base_url, model, has_api_key, privacy_mode}`). Never exposes raw `api_key`.
   - `POST /api/settings/llm` → payload `{provider: LLMMode, base_url?: str, model?: str, api_key?: str}` → calls `get_gateway_config().update(...)` and returns `to_public_dict()`.
2. **Executive Analytics (`GET /api/analytics/executive`):**
   - Aggregated read-only SQLite queries (ZERO raw appeal text or PII!):
     - `totals`: `{total_appeals, total_incidents, grouped_incidents, safety_critical_incidents, disputed_incidents, reopened_incidents, confirmed_incidents, outbox_emails, sla_escalations}`
     - `by_category`: `[{category, incidents, appeals}]`
     - `by_department`: `[{department_id, department_name, incidents, appeals, critical}]`
     - `by_building`: `[{building, incidents, appeals, critical}]` (non-empty buildings, top 8)
     - `by_intent`: `[{intent_type, incidents, appeals}]`
     - `recurring`: list of top active incidents with `reopen_count > 0` or `appeal_count >= 3` (use depersonalized title `Чувствительное обращение (категория «Конфликт интересов»)` if `is_sensitive_conflict`!).
3. **Read-Only SQL AI Agent (`backend/services/sql_agent.py` + `POST /api/analytics/ask`):**
   - Payload: `{question: str (min 3 chars)}`.
   - **Strict safety guard:**
     - Opens SQLite in read-only URI mode (`sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)`).
     - Validates SQL strictly: must be a single `SELECT` statement (`^\s*SELECT\b`), no `;`, no comments (`--`, `/*`), no write/DDL/pragma keywords (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `REPLACE`, `ATTACH`, `PRAGMA`, `VACUUM`), and MUST NOT reference private text columns (`raw_text`, `redacted_text`, `clarification_answer`, `appeals.text`, `body`, `recipient`). Always enforces `LIMIT 25`.
   - **100% Offline Deterministic NL→SQL Router (with optional LLM enhancement when non-local):**
     - Supports rector/executive questions reliably offline:
       1. Reopened / repeated after Resolved (*«повторились» / «после решено» / «переоткрыт»*) → queries `incidents` where `reopen_count > 0 OR status = 'reopened'` (with safe title fallback for sensitive conflicts).
       2. Buildings / rooms hotspots (*«корпус» / «аудитор» / «где больше»*) → `GROUP BY building` ordered by appeals DESC.
       3. Departments load & criticals (*«подразделен» / «служб» / «нагрузк»*) → `GROUP BY recommended_department_name`.
       4. FAQ vs process delays vs incidents (*«faq» / «справк» / «задержк» / «тип»*) → `GROUP BY intent_type`.
       5. SLA / escalations / emails (*«sla» / «эскалац» / «просроч» / «письм»*) → `notifications_outbox` / `incident_events` aggregated counts by incident/trigger.
       6. Critical / safety (*«критич» / «безопасн» / «critical»*) → `priority = 'critical' OR is_safety_critical = 1`.
       7. Default fallback → aggregated summary `GROUP BY category`.
     - Returns `{question, answer_summary, sql, columns, rows, row_count, llm_mode}`.
4. **Tests (`backend/tests/test_api_p0.py`):**
   - Cover `GET/POST /api/settings/llm`, `GET /api/analytics/executive`, and `POST /api/analytics/ask` (including testing a reopened incident answering *"Какие проблемы повторились после Решено?"*, and verifying unsafe SQL validator rejects write/private-column queries).

## Frontend Requirements (`frontend/**`)
Keep all existing T01–T04 features (Staff Queue, React Flow Graph, 3-Role Privacy, Email Outbox, SLA Simulation, Mobile-First Demo UComplex) intact and working!
1. **Install `recharts`** in `frontend/` and keep zero lint/build errors.
2. **4-Tab Header Navigation (`brand-header`):**
   - `Очередь проблем` | `Демо UComplex` (with disputed badge) | `Дашборд` | `Бенчмарк`.
   - Make the active **mode pill** in the right side of the header clickable (`Локальный ИИ` / `Gemini` / `Ollama`) to open the **LLM Provider Switch Modal** (`GET/POST /api/settings/llm`):
     - Lets the user switch between `Локальный ИИ (офлайн)`, `Gemini (Google AI Studio)`, and `Локальная Ollama (контур ЧГУ)`, shows privacy badge (`100% локально` vs `Облако без ПДн`), optional API key input for Gemini, and updates header status immediately!
3. **Tab 3 — Executive Dashboard + SQL AI Agent (`frontend/src/components/executive-dashboard.tsx`):**
   - Compact KPI row from `/api/analytics/executive` + 1-click button to load `Демо 350` if DB is empty.
   - 2–3 crisp **Recharts** charts in UniPulse ЧГУ palette (`#0B262B`, `#0F8A7E`, `#57B8D7`, `#D9A74A`, `#B91C1C`):
     - BarChart: **Обращения и проблемы по категориям**
     - BarChart: **Нагрузка на подразделения ЧГУ**
     - Clean breakdown card: **Проблемные корпуса** + **Типы обращений (`Инцидент` / `FAQ` / `Задержка процесса` / `Предложение`)**
   - **SQL ИИ-Аналитик для руководства (`POST /api/analytics/ask`):**
     - 4 preset chips (`Какие проблемы повторились после Решено?`, `Какие корпуса дают больше всего обращений?`, `Сравнить FAQ, задержки процессов и реальные сбои`, `Нагрузка и критические проблемы по подразделениям`) + free-text input + `Спросить`.
     - Displays `answer_summary`, clean responsive results table (`columns`/`rows`), `llm_mode` badge, and collapsible **`Показать read-only SQL`** block.
4. **Tab 4 — Benchmark View (`frontend/src/components/benchmark-view.tsx`):**
   - Fetches `GET /api/benchmark/run` on open + `Перезапустить проверку` button.
   - Displays prominent metric cards: **Pairwise F1**, **Precision**, **Recall**, **Точность маршрутизации**, **Safety Recall**, **Экономия времени (%)** (with manual vs assisted minutes + processing seconds), **False Merges**, **Missed Links**.
   - Displays **Сложные контрольные кейсы (`hard_cases_summary`)** table with clear green `Пройден` / crimson `Не пройден` badges.

## Acceptance Criteria
- `.venv/bin/python -m pytest -v backend/tests/` passes all tests (15 existing + new T05 tests).
- `cd frontend && npm run lint` and `cd frontend && npm run build` (or `-- --webpack` if sandbox blocks Turbopack) pass with zero errors.
- Live browser verification with FastAPI (`:8000`) + Next.js (`:3000`):
  - `Дашборд` renders Recharts charts on `Демо 350`, SQL AI Agent answers *«Какие проблемы повторились после Решено?»* with verifiable read-only SQL & table.
  - `Бенчмарк` displays real Precision/Recall/F1, Time Saved, and Hard Cases (all passed).
  - Provider Switch modal switches `Локальный ИИ ↔ Ollama ↔ Gemini` cleanly without errors.
- Zero files touched outside Allowed Scope; zero new `.md` files created.

## Handoff (Codex Updates Only This Section — Max 5 Bullets)
- T05 реализована в Allowed Scope. Дашборд, бенчмарк и настройки провайдера подключены к API.
- SQL-аналитик выбирает запрос локально. SQLite открывается в `mode=ro`, доступ к столбцам ограничен, выдача до 25 строк. Для проблем используются обезличенные подписи.
- Проверки прошли. `.venv/bin/python -m pytest -v backend/tests/` (29 тестов), `cd frontend && npm run lint`, `cd frontend && npm run build -- --webpack`.
- Safari на отдельной SQLite-базе. Демо 350, графики, переоткрытие через очередь и одна строка в SQL-ответе. Бенчмарк F1 94,6%, 5/5 контрольных кейсов.
- Переключение Ollama, выбор Gemini с резервным локальным режимом и возврат в офлайн проверены в Safari. Активация Gemini с тестовым ключом покрыта API-тестом. Инференс Gemini/Ollama не проверялся.
