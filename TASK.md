# TASK.md — Current Assignment for Codex

> Overwritten in place for every new task. Never duplicate into `TASK_01.md`, `TASK_02.md`, etc.

- **Task ID:** T03 (P1.1 Originality: Live `#002` Clarification + Demo UComplex Embedded Widget)
- **Recommended Reasoning Effort:** `medium`
- **Status:** `READY_FOR_CODEX`

## Objective
Implement the P1.1 killer demo flow for **UniPulse ЧГУ**:
1. **Live `#002` Clarification** both inside the Staff Workspace (`IncidentCard`) and inside the **Demo UComplex** student portal widget — calling `POST /api/appeals/{id}/clarify` and updating the Evidence Graph, counts, rationale, and split incident live.
2. **Demo UComplex Embedded Widget** (switched from the top brand header alongside `Рабочее место сотрудника`) featuring realistic ЧГУ student portal context, live disputed-appeal clarification prompt, multimodal appeal intake (**text + voice Web Speech API with safe offline fallback + photo attachment preview**), and **2 live RAG self-service chips** backed by FastAPI.

## Allowed Scope (Files / Folders Codex May Touch)
- `backend/api/routes.py`
- `backend/db/repository.py`
- `backend/tests/test_api_p0.py`
- `frontend/**`
- **DO NOT touch** `backend/core/**`, `data/**`, `STATE.md`, `AGENTS.md`, or `.gitignore`.
- **ZERO extra `.md` files:** Never create any new `.md` file anywhere in the repository.

## Backend Additions (Minimal & Strictly Typed)
Add 3 lightweight endpoints in `backend/api/routes.py` (+ helper in `backend/db/repository.py` + pytest coverage in `backend/tests/test_api_p0.py`):
1. **`GET /api/kb/suggest?q=<text>&limit=2`**
   - Calls `backend.core.rag.get_kb().search(q, top_k=min(limit, 4))` (returns `[]` if `len(q.strip()) < 3`).
   - Returns `list[RagSource]`.
2. **`GET /api/appeals/disputed`**
   - Queries active (non-superseded) `incident_appeals` where `is_disputed = 1` joined with `appeals` and `incidents`.
   - Returns `list` of `{appeal_id, external_id, incident_id, incident_title, timestamp, text: redacted_text, disputed_reason, clarification_question}` ordered by `appeal_id ASC`.
3. **`POST /api/appeals/intake`**
   - Accepts JSON: `{text: str (min 5 chars), building?: str, room?: str, is_anonymous: bool = False, source: str = "ucomplex_widget", attachment_name?: str}`.
   - Generates a unique `external_id` (e.g. `#UC-{short_id}`) and current ISO timestamp, appends attachment note if provided (keeping text clean), calls `repo.import_appeals([appeal], [])`, looks up the incident assigned to that appeal, and returns `{external_id, appeal_id, incident_id, incident_title, category, priority, intent_type, status, is_safety_critical, rag_sources}`.
   - Consistent `ErrorEnvelope` on validation errors.

## Frontend Features (`frontend/**`)
Preserve the exact ЧГУ UniPulse design system (`#0B262B`, `#0F8A7E`, `#F4F7F6`, `#E6F2EF`, `#F6E4B4`, crimson `#B91C1C`) and keep all existing T02 P0 workflows intact!

1. **Top Header View Switcher:**
   - Add clean 2-tab navigation in `brand-header`:
     - **`Рабочее место сотрудника`** (existing T02 Triage Workspace)
     - **`Демо UComplex`** (with badge count if there are pending disputed clarifications like `#002`!)
2. **Live Clarification Inside Staff Workspace (`IncidentCard` → disputed `AppealCard`):**
   - Inside the amber `#F6E4B4` disputed callout (e.g. `#002`), add an interactive **«Ответить на уточнение вживую»** block:
     - Text input (so staff or jury can type any reply, e.g. *«остальные сайты открывались»*).
     - 2 quick-fill chips for smooth 5-minute demo:
       - `Остальные сайты открывались, не работал только UComplex` (triggers `split_to_new`)
       - `Другие сайты тоже не открывались, интернета не было` (triggers `keep`, clears disputed status)
     - Submit button calling `POST /api/appeals/{appeal.id}/clarify` with `{clarification_text, source: "staff_edit"}`.
     - On success: immediately updates `detail` (`updated_incident`), redraws the React Flow Evidence Graph live, refreshes KPI strip & queue, displays `explanation` in a clear notice, and if `created_incident` was created (`split_to_new`), shows an **`Открыть новую проблему →`** action button!
3. **Demo UComplex Student Portal + Embedded UniPulse Widget (`frontend/src/components/ucomplex-demo.tsx`):**
   - Clean, realistic mock of the **ЧГУ UComplex** personal account (header «UComplex • Личный кабинет студента ЧГУ», demo schedule card for today's classes, quick campus links, clearly labeled as `Демо-интеграция виджета UniPulse`).
   - **Block A — Live Pending Clarifications (`GET /api/appeals/disputed`):**
     - If disputed appeals exist (e.g. `#002`), highlights an interactive card: *«UniPulse просит уточнить ваше обращение #002»* with `clarification_question`, 2 quick-reply chips + free-text input (`POST /api/appeals/{id}/clarify` with `source: "ucomplex_widget"`).
     - After submitting, displays the AI decision explanation (`split_to_new` vs `keep`) and a prominent **`Показать обновлённый граф у сотрудника →`** button that switches to `Рабочее место сотрудника` and opens the updated/split incident directly!
   - **Block B — Embedded UniPulse Appeal Widget (Text + Voice + Photo + 2 Live RAG Chips):**
     - **Text input** + quick-fill demo scenario chips (e.g. *«Как получить справку об обучении?»* to trigger FAQ RAG chips, *«Запах гари из розетки в ауд. 108»* to trigger CRITICAL safety).
     - **Voice dictation button:** Uses browser `SpeechRecognition` / `webkitSpeechRecognition` (`lang = "ru-RU"`) when available; when unsupported or denied, offers an instant 1-click fallback (*«Демо-диктовка (микрофон недоступен)»*) that fills a realistic spoken Russian transcript so live demo never breaks!
     - **Photo attachment control:** File picker (`accept="image/*"`) with thumbnail preview & remove button, PLUS a 1-click *«Приложить демо-фото (ошибка UComplex)»* button for quick demo without hunting local files.
     - **Optional fields:** Корпус selector (Главный корпус, ИМФиИТ, Медицинский институт, ИЭиФ, Общежитие №1), Аудитория input, checkbox `Отправить анонимно`.
     - **2 Live RAG Self-Service Chips:** Debounced (250 ms) call to `GET /api/kb/suggest?q=<text>&limit=2`. Renders up to 2 cards under *«База знаний ЧГУ — возможно, ответ уже есть»* (`title`, `snippet`, `source_type` chip) + button *«Помогло, обращение не нужно»* (increments a local «Решено без тикета (RAG)» counter and clears the form).
     - **Submit (`POST /api/appeals/intake`):** Sends the appeal to FastAPI, shows confirmation card with `external_id`, assigned category/priority (including CRITICAL alert if safety), and a **`Открыть в очереди сотрудника →`** button that switches tabs and selects that exact incident!

## Acceptance Criteria
- `.venv/bin/python -m pytest -v backend/tests/` passes with new tests covering `/api/kb/suggest`, `/api/appeals/disputed`, and `/api/appeals/intake`.
- `cd frontend && npm run build && npm run lint` passes with zero errors.
- Live E2E verification with FastAPI (`:8000`) + Next.js (`:3000`):
  - Load `Демо 5` → open `Демо UComplex` → see `#002` clarification prompt → send *«остальные сайты открывались»* → jump back to Staff Workspace → Room 305 drops from 3 to 2 appeals, `#002` is in its own incident, Evidence Graph and audit log updated live.
  - In `Демо UComplex`, typing *«как получить справку об обучении»* shows 2 live RAG chips from `/api/kb/suggest`; submitting a new appeal via `/api/appeals/intake` immediately appears in the Staff Queue.
- No files modified outside Allowed Scope; zero extra `.md` files created.

## Handoff (Codex Updates Only This Section — Max 5 Bullets)
- T03 реализована: 3 типизированных API, живые уточнения сотрудника и студента, виджет UComplex с диктовкой, превью фото и самопомощью по RAG.
- E2E Chromium с FastAPI :8000 и Next.js :3000: #002 отделяется, группа ауд. 305 уменьшается с 3 до 2, граф, KPI, очередь и аудит обновляются. Проверен и ответ сотрудника, сохраняющий группу.
- Запрос о справке показал 2 источника RAG. Проверены счётчик без тикета, демо-диктовка, оба превью фото, CRITICAL в очереди и мобильная вкладка. Физический микрофон не проверялся.
- Проверка из корня: `.venv/bin/python -m pytest -v backend/tests/` — 11/11. `cd frontend && npm run build -- --webpack && npm run lint` — успешно. Стандартный `npm run build` (Turbopack) в этой среде получает EPERM при открытии служебного порта.
