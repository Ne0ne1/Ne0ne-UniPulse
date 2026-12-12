# TASK.md — Active Task `T19.2`: Final Polish — Live Voice AI Everywhere, Real ChSU Hierarchy & Modern Product Design

> Overwritten in place by Antigravity. Never create extra `.md` files.
> Read `AGENTS.md`, `STATE.md`, and inspect current `frontend/src/components/staff/**`, `frontend/src/components/executive-dashboard.tsx`, `backend/api/staff_routes.py`, `backend/db/repository.py`, and `backend/core/llm_gateway.py`.
> Execute ONLY `T19.2` within `Allowed Scope`. Keep all backend tests green and keep `/ucomplex` intact.

## Goal — Make It Feel Like a Real, Live, Buyable University Product (Zero "AI-Slop")
Fix every UX pain point found during live hands-on testing:
1. **Fix broken second "Взять" & disappearing active tasks:** Employee can hold 1 or multiple claimed tasks cleanly; ALL of their active claimed tasks appear prominently in a clear, well-designed **«Ваши задачи в работе»** section at the top with big obvious **«Открыть»** buttons and countdown timers (never hidden in a tiny link or dropped when taking a 2nd task).
2. **Make AI unmistakably LIVE and useful (with Voice Input 🎤):**
   - **Remove dead static "Подсказки ИИ" text walls** from `case-view.tsx`.
   - Replace with a **live Case AI Assistant chat** inside the case (`POST /api/staff/cases/{id}/ask-ai`) with a **microphone button** (Web Speech API `ru-RU`), powered by local **Ollama `qwen2.5:7b`** (with clean offline fallback): employee can ask about the 18 merged appeals, past recurrences, or next steps, and see a live `ИИ · qwen2.5:7b` response!
   - **AI-routed «Нужна помощь другого отдела» (NO absurd "Общежитие ЧГУ" dropdown for ИМФиТ!):** Employee simply writes or dictates what happened on site (e.g. *"пришёл чинить Wi-Fi, но тут искрит розетка"* or *"нужна помощь, конфликт в аудитории"*), and the backend (`POST /api/staff/cases/{id}/help` with optional `target_department_id`) uses AI/pipeline to **automatically pick the right department** for this campus object and route the help request there, telling the employee which service was notified.
   - **Natural completion field:** Rename confusing *"Итог для заявителя"* to plain Russian **«Что вы сделали?»** (with mic 🎤). Employee writes/dictates a short note (*"перезагрузил свитч, интернет есть"*); clicking **«Сформировать ответ студенту (ИИ)»** (or auto-polishing on complete) lets `qwen2.5:7b` turn it into a polite applicant notification sent via SMTP/Outbox.
3. **Real ChSU Executive Hierarchy (verified against `chesu.ru`):**
   - **Ректор (`rector`):** Does NOT see a flat list of individual sysadmins! Sees **real ChSU Institutes & Campus Units**:
     - *Институт математики, физики и информационных технологий (ИМФиТ)*
     - *Медицинский институт*
     - *Институт экономики и финансов*
     - *Агротехнологический институт*
     - *Юридический факультет*
     - *Общежитие ЧГУ (ул. Льва Яшина, 31)*
     - *Библиотека и кампусные сервисы*
     Each shows realistic live stats: **Поступило · Решено · В работе · Среднее время · Доля решённых**, with clean drilldown into that unit's summary (no noisy raw ticket dump) + «Обращения мне» + **Voice-enabled Executive AI Analyst (`qwen2.5:7b`)**.
   - **Проректор (`vice_rector`):** Sees **Vice-Rector Directions** (ИТ и цифровая среда · Инженерная инфраструктура и ремонт · Общежития и питание · Учебный процесс и кадры) with the same clean aggregated metrics (Поступило · Решено · Скорость · Качество/Доля решённых) and drilldown into direction-level overview — NOT individual technician cards.
   - **Директор института (`director` — ИМФиТ):** Sees **departments/services of ИМФиТ** → clicks into a department to see which staff members completed how many tasks + «Обращения мне» + Voice-enabled AI Analyst.
4. **Voice Input (🎤) in Executive AI Analyst:** Add a clean microphone button (Web Speech API `ru-RU`, same clean pattern as `/ucomplex`) right inside the Executive AI Analyst input so the rector/director can ask live voice questions on stage!
5. **Modern, Crisp, Non-Slop Visual Design (T-Bank Business / Linear / Notion aesthetic):**
   - Soft neutral canvas (`#F6F7F9`), crisp white surface cards (`#FFFFFF`) with subtle shadow (`0 1px 3px rgba(15, 23, 42, 0.06)`), `14px`–`16px` rounded corners, clean spacing, generous breathing room, clear visual hierarchy, prominent primary actions, smooth loading indicator (`ИИ анализирует · qwen2.5:7b`) when Ollama is working.
   - Make «Очередь отдела», «Мои дела», «Дело в работе», and Executive views genuinely pleasant, fast, and intuitive to use on `1440×900`, `1280×800`, and `390×844`.

## Allowed Scope (ONLY these files)
- `backend/core/schemas.py` (add `CaseAskAiRequest`, `CaseAskAiOut`, make `target_department_id` optional in `StaffHelpRequest`, add `hierarchy_level` / `units` summary items in `StaffTeamOverview`)
- `backend/core/llm_gateway.py` (add `answer_case_question(...)` using Ollama `qwen2.5:7b` with grounded fallback over the case's appeals & history)
- `backend/db/repository.py` (support auto-routing help requests when `target_department_id` is omitted, ensure multiple active claims per user work cleanly without breaking queue/my-cases, build realistic ChSU hierarchy breakdown for `rector` [institutes/objects], `vice_rector` [directions], and `director` [institute departments with per-employee drilldown])
- `backend/api/staff_routes.py` (add `POST /api/staff/cases/{id}/ask-ai`, allow `POST /api/staff/cases/{id}/help` without manual `target_department_id`, return hierarchy units in `GET /api/staff/executive/team`)
- `backend/tests/test_staff_workspace.py` (add tests for multi-claim per employee, `ask-ai`, AI-routed help without manual department, and rector/vice-rector/director hierarchy views)
- `frontend/src/lib/staff-api.ts` (typed `askCaseAi`, optional `target_department_id` in `requestHelp`, hierarchy unit types)
- `frontend/src/components/staff/**` (redesign queue, multi-claim «Ваши задачи в работе», clean Case View with live Voice AI Chat + free-text AI help routing + «Что вы сделали?», polished «Мои дела», and 3-tier Executive Hierarchy views)
- `frontend/src/components/executive-dashboard.tsx` (add voice mic button 🎤 + smooth `ИИ анализирует · qwen2.5:7b` indicator + cohesive modern card polish)
- `frontend/src/app/globals.css` (modern T-Bank/Linear/Notion-grade light palette, card elevation, spacing, typography, voice button states)

**FORBIDDEN in T19.2:** Do NOT modify `data/**`, `backend/core/validator.py`, `backend/core/assistant.py`, `backend/core/security.py`, `frontend/src/app/ucomplex/**`, `frontend/src/components/ucomplex-demo.tsx`, `frontend/src/components/iphone/**`, or `frontend/src/app/mobile-ucomplex.css`.

## Verification Commands
```bash
PYTHONPATH=. .venv/bin/pytest backend/tests -q
cd frontend && ./node_modules/.bin/tsc --noEmit && npm run lint && npm run build -- --webpack
```
Also verify in real Chromium (`1440×900`, `1280×800`, `390×844`) against running backend + Ollama:
- Take 1st AND 2nd task as ИМФиТ admin → both stay cleanly visible in «Ваши задачи в работе» with prominent «Открыть» buttons; nothing disappears or breaks.
- Open task → ask live AI chat a question (with mic icon visible) → send free-text «Нужна помощь» (no «Общежитие ЧГУ» dropdown!) and see AI route it automatically → fill «Что вы сделали?» and complete cleanly.
- Switch to Директор ИМФиТ (departments -> employees drilldown), Проректор (directions overview), and Ректор (real ChSU institutes/objects overview + live voice AI analyst).

## Handoff
- У проректора 6 профильных служб. Состав проверяется и для ранее выданных сессий.
- Руководители видят сложность, долю дел без связанного повтора и «Отметить за период». Дела исполнителя доступны из строки сотрудника.
- В «Моих делах» есть личный результат. В учебной истории шести служб по 2–3 вымышленных сотрудника. Подпись об учебных записях показана отдельно от имён.
- `PYTHONPATH=. .venv/bin/pytest backend/tests -q` — 190 тестов.
- `cd frontend && ./node_modules/.bin/tsc --noEmit && npm run lint && npm run build -- --webpack` — зелёный. Все 4 роли проверены в Chromium на 1440×900, 1280×800 и 390×844.
