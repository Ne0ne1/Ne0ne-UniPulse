# TASK.md — Current Assignment for Codex

> Overwritten in place for every new task. Never duplicate into `TASK_01.md`, `TASK_02.md`, etc.

- **Task ID:** T02 (P0 Frontend: Next.js + TypeScript + Tailwind + `@xyflow/react`)
- **Recommended Reasoning Effort:** `medium`
- **Status:** `READY_FOR_CODEX`

## Objective
Build the P0 **UniPulse ЧГУ** Staff Triage Workspace in `frontend/` using Next.js (App Router), TypeScript, Tailwind CSS, `@xyflow/react`, and `lucide-react`, styled in the official ЧГУ UniPulse palette from `STATE.md` and wired directly to the live FastAPI backend (`http://localhost:8000`).

## Allowed Scope (Files / Folders Codex May Touch)
- `frontend/**` (create Next.js app, components, typed API client, styles)
- **DO NOT touch** `backend/**`, `data/**`, `STATE.md`, `AGENTS.md`, or `.gitignore`.
- **ZERO extra `.md` files:** If Next.js scaffolding creates `frontend/README.md`, delete it immediately! Only `AGENTS.md`, `STATE.md`, and `TASK.md` may exist in the repository.

## Tech Stack & Brand Design System
- **Framework:** Next.js (App Router, `src/` directory, TypeScript strict) + Tailwind CSS + `@xyflow/react` + `lucide-react`.
- **API Base URL:** `process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"`.
- **Official ЧГУ UniPulse Palette (mandatory):**
  - Petrol `#0B262B` — header/sidebar/dark institutional accents & primary headings
  - Mint `#0F8A7E` — primary CTAs, active tabs, confirmed badges, routed states
  - Canvas `#F4F7F6` — page background
  - Surface `#E6F2EF` — highlight cards, selected queue item, KPI accents
  - Hypothesis / Disputed Banner `#F6E4B4` (with warm amber border `#D9A74A` & dark text `#5C3D0A`) — for `Гипотеза ИИ` and `Спорная связь` (`#002`)
  - Safety CRITICAL `#B91C1C` / `#FEE2E2` — strictly reserved for `is_safety_critical` / `priority === "critical"`
- **Language:** Clean Russian UI everywhere, desktop-first split layout optimized for `1280×800` / `1440×900` live projector defense.

## Typed API Integration (`frontend/src/lib/types.ts` + `frontend/src/lib/api.ts`)
Mirror `backend/core/schemas.py` exactly and handle `ErrorEnvelope` (`{error: {code, message, details}}`) cleanly in toast/inline alerts:
- `GET /api/health` → `{status, llm_mode}`
- `GET /api/departments` → `DepartmentIn[]`
- `GET /api/analytics/summary` → KPI strip (`total_incidents`, `total_appeals`, `grouped_incidents`, `safety_critical_incidents`, `disputed_incidents`, breakdowns)
- `POST /api/import/csv` → multipart `appeals_file` (+ optional `departments_file`), OR 1-click demos:
  - `POST /api/import/csv?use_demo=true&demo_set=5` (классический стенд `#001–#005`)
  - `POST /api/import/csv?use_demo=true&demo_set=350` (полный датасет 350 обращений)
- `POST /api/demo/reset` → clears incidents/appeals (keeps departments & KB)
- `GET /api/incidents` → filters: `category`, `priority`, `status`, `intent_type`, `department_id`, `only_groups`, `search`
- `GET /api/incidents/{id}?role=staff` → `IncidentDetail` (`appeals`, `rag_sources`, `graph`, `events`)
- `POST /api/incidents/{id}/actions` → `{action, appeal_id?, target_incident_id?, department_id?, status?, actor_role: "staff", note?}` → returns updated `IncidentDetail`
- `GET /api/export/incidents?format=csv` and `?format=json` → browser download links/triggers

## Required P0 Features & User Flows
1. **Top Brand Header & Import / Export Bar:**
   - Brand lockup: **UniPulse ЧГУ** (`Цифровой пульс университета`) + live status pill (`API OK` + `Локальный ИИ` / `Gemini` mode from `/api/health`).
   - File upload controls (drag-and-drop / file picker for `appeals.csv` + optional `departments.csv`) with `Импорт CSV` button.
   - 1-click demo buttons: **`Демо 5 (#001–#005)`**, **`Демо 350`**, and **`Сбросить стенд`** (`POST /api/demo/reset`). Note: clicking Demo 5 or Demo 350 a second time without reset MUST call `/api/import/csv` directly and display the returned idempotency toast (`Импортировано: 0, пропущено дублей: N, время: X мс`).
   - Export buttons: **`Экспорт CSV`** and **`Экспорт JSON`**.
   - Compact KPI strip from `/api/analytics/summary` (Обращений, Инцидентов, Групп >1, CRITICAL, Спорных связей).
2. **Left Pane — Очередь проблем (Triage Queue):**
   - Search input + quick filter chips (`Все`, `Только группы`, `CRITICAL`, `Спорные связи`, `FAQ`, `Задержка процесса`) + dropdowns for `Категория`, `Статус`, `Подразделение`.
   - Note: `Спорные связи` quick filter can filter client-side on `has_disputed_links === true`; other filters use `/api/incidents` query params.
   - Incident list cards clearly highlight:
     - `CRITICAL • Безопасность` crimson badge (top of queue when `is_safety_critical`)
     - `intent_type` distinction badges: **`Инцидент`**, **`FAQ (справка)`**, **`Задержка процесса`**, **`Предложение`**
     - **`Гипотеза ИИ`** (`#F6E4B4`) vs **`Подтверждено`** (`#0F8A7E` + lock icon when `locked_by_human`)
     - **`Спорная связь`** amber badge when `has_disputed_links` (e.g. `#002`)
     - Appeal count (`3 обр.`), location (`building` / `Ауд. room`), `time_window_label`, confidence %, `recommended_department_name`, status label.
3. **Right Pane — Карточка проблемы + Интерактивный граф связей (`@xyflow/react`):**
   - **Hypothesis Banner (`#F6E4B4`):** Shown when `is_hypothesis === true` (*«Причина и объединение являются гипотезой ИИ до подтверждения сотрудником»*). Turns into a mint confirmation strip when `locked_by_human && !is_hypothesis`.
   - **Interactive Evidence Graph (`@xyflow/react`):**
     - Renders `detail.graph.nodes` and `detail.graph.edges` (`@xyflow/react/dist/style.css` imported!).
     - Custom styled nodes by `node.type` (`appeal`, `location`, `service`, `incident`, `department`) in ЧГУ UniPulse palette.
     - Disputed nodes/edges (`is_disputed: true`) highlighted in amber dashed style; `is_critical` in crimson.
     - Includes `<Controls />`, `<Background />`, auto `fitView` on incident/graph change, and clicking an `appeal` node highlights/scrolls to that appeal below.
   - **Human-in-the-Loop Action Controls (all trigger live recalculation of detail, graph, KPI strip, and queue):**
     - **`Подтвердить`** (`action: "confirm"`)
     - **`Маршрутизировать`** (`action: "route"` with department dropdown from `/api/departments`)
     - **`Объединить с…`** (`action: "merge_into"` with modal/popover selector of another active incident; after merge, refreshes queue and opens the merged target incident)
     - **`Эскалировать`** (`action: "escalate"`) and **`Статус`** dropdown (`status_change` / `reopen`)
   - **Appeals Breakdown & Split:**
     - Lists every `AppealDetail`: `external_id`, `timestamp`, `redacted_text` (with PII badge if `pii_detected.length > 0` + toggle to show original `text`), `link_reason`, `similarity_score`.
     - If `appeal.is_disputed` (e.g. `#002`): render a `#F6E4B4` highlight box displaying `disputed_reason` and `clarification_question`.
     - **`Отделить в новую проблему`** button (`action: "split_appeal"`) on each appeal when `appeal_count >= 2`: recalculates `appeal_count` & graph live, refreshes queue, and shows a toast with a button to open the newly created incident (`created_incident_id` from last audit event).
   - **Rationale, RAG Sources & Audit Trail:**
     - `summary`, `grouping_rationale`, `recommended_action`.
     - `rag_sources` cards (`title`, `snippet`, `source_type` badge).
     - Collapsible `История действий` from `detail.events`.

## Acceptance Criteria
- `cd frontend && npm run build` exits with code 0 (zero TypeScript or Next.js build errors).
- `cd frontend && npm run lint` passes (or zero blocking errors).
- With backend running on `:8000` and frontend on `:3000`:
  - 1-click `Демо 5` shows 3 cards (`#001+#002+#003` with disputed `#002`, `#004` projector, `#005` certificate), interactive React Flow Evidence Graph renders all nodes/edges cleanly, and Confirm / Split / Merge / Route update counts, queue, and graph live without page reload.
  - 1-click `Демо 350` loads 350 appeals, puts `CRITICAL` safety incidents at the top, separates `FAQ` vs `Задержка процесса`, and Export CSV/JSON downloads valid files.
- No files modified outside `frontend/**`, and zero extra `.md` files created.

## Handoff (Codex Updates Only This Section — Max 5 Bullets)
- T02 реализована в `frontend/`: русская очередь с фильтрами и KPI, типизированный API, интерактивный граф, спорная связь #002, RAG и история.
- В Chromium с FastAPI и локальным ИИ проверены оба демо, повторный импорт без дублей, CSV-импорт и ошибки, сброс, экспорт, Confirm / Split / Merge / Route / Escalate / Status и граф на 1280×800 и 1440×900. Демо 350 обновило KPI примерно за 2 с.
- Сборка и линтер прошли без ошибок. Команда из корня: `cd frontend && npm run build && npm run lint`.
- Для запуска при работающем FastAPI на :8000: `cd frontend && npm run dev`. По T02 открытых пунктов нет.
