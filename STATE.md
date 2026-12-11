# STATE.md — UniPulse ЧГУ (Single Source of Truth · v2 Official Upgrade)

> Updated **in place** by Antigravity. Keep compact (< 120 lines). Never create extra `.md` files.

## Status & Deadlines
- **Phase:** Post-Audit Upgrade (`v2.1` — 4 focused jury-criterion tasks `T09 → T10 → T11 → T12` after independent audit scored `70/100`).
- **Deadline:** 12 Dec 2026, 09:00 (live defense on MacBook; jury asks live free-text appeals & analytics questions).
- **Hardware:** MacBook Air 16 GB RAM | Python 3.13.5 | Node v24.22.2.
- **API & Local-First AI:** Primary production story for ChSU (152-ФЗ) = **Local LLM on ChSU server via Ollama (`qwen2.5:3b` / `qwen2.5:7b`, auto-used for live edge-case appeals, summaries, and Rector NL-to-SQL)** + zero-hardcode deterministic/semantic local fallback (`local_fallback`, works when Ollama is OFF) + optional Gemini API + official **Email notifications (SMTP + Outbox log, NO Telegram)**.
- **Product UX Architecture (Agreed v2.1):**
  - **Two clean separate routes (no cluttered mega-header):**
    1. **`/`** — Clean ChSU Staff & Rector Portal (Services `D01–D14` + Rector Dashboard; technical Benchmark moved to `/benchmark` or subtle footer link "Для жюри"). Minimal buttons (3 filters, 3 clear staff actions), Evidence Graph collapsed by default behind *"Показать схему связей ИИ"* (only on groups `>= 2`).
    2. **`/ucomplex`** — Authentic **UComplex ChSU (`ucomplex.org`)** visual style inside iPhone 17 Pro (`393×852`) + optional outside-the-phone **Split-экран · Живой граф ИИ** toggle for live jury demo.

## Official ChSU v2 Data & Domain Truth (`data/`)
- **`data/appeals.csv` (`appeals_v2.csv`):** 500 official synthetic appeals (`2026-11-24`..`2026-12-09`), columns: `appeal_id, created_at, author_role, channel, building, room, text, data_origin`. (`appeals_demo5.csv` = 5 real v2 rows `#001..#005` covering `3-21` Wi-Fi + disputed UComplex + `3-21` heating + `3-29` critical socket; `appeals_legacy.csv` preserved for backward compatibility).
- **`data/departments.csv` (`departments_v2.csv`):** 14 official ChSU units **`D01..D14`** verified against `chesu.ru`, columns: `department_id, department_name, responsibilities, official_scope_summary, related_units, source_url, verification_note, verified_at, dataset_note`. `D09` is explicitly marked as **conditional route (`route_is_conditional=true`)**; co-executors (`related_department_ids`, e.g. `D13 + D05`, `D06 + D02`) are first-class.
- **7 Official ChSU Objects (`backend/core/campus.py`):** `Учебный корпус №1, ул. А. Шерипова, 32` | `Учебный корпус №2, ул. А. Шерипова, 32` | `Учебный корпус, б-р Дудаева, 17` (hyphenated rooms `2-05`, `3-21`, `3-29`, `3-42`…) | `Общежитие, ул. Льва Яшина, 31` | `Столовая, б-р Дудаева, 17` | `Пищеблок, ул. Субры Кишиевой (Киевская), 33` | `Библиотека, ул. А. Шерипова, 32`.
- **`data/kb_regulations.json`:** Official ChSU rules (`chesu.ru` links, certificate SLA = **5 working days**, EBS Lan remote access, D01–D14 routing, institutional memory of `02.12` Room `3-21` outage).

## Typed Integration Contract (`backend/core/schemas.py` → `backend/api` → `frontend`)
- **Ownership boundary:** `backend/core/` = pure stateless computation (`campus.py`, `normalizer.py`, `privacy.py`, `pipeline.py`, `rag.py`, `embeddings.py`, `llm_gateway.py`). `backend/db/` + `backend/api/` = SQLite WAL persistence, idempotent migrations, audit log, manual-override locking.
- **Core entrypoints (`backend/core/pipeline.py`):**
  - `parse_appeal_row(row)` & `parse_department_row(row)` → universal v2 + legacy CSV row parsers.
  - `preview_appeal(appeal: AppealIn, departments: list[DepartmentIn]) -> AppealPreviewOut` (< 15 ms live preview while typing).
  - `analyze_batch(appeals, departments, existing, use_llm) -> BatchAnalysisOut` (populates `related_department_ids`, `route_source_url`, `route_is_conditional`, `is_recurring_wave`, `recurrence_label`, and compact `EvidenceGraph` with `appeal_cluster` overflow node `+ ещё K однотипных обращений`).
  - `reevaluate_clarification(...) -> ClarificationOut` & `run_benchmark(...) -> BenchmarkOut` (auto-runs 500-row `benchmark_gold_v2.csv`).
- **v2 API Contract (`T06`):**
  - `POST /api/import/csv`: accepts BOTH v2 CSV columns (`appeal_id/created_at/...`, `department_id/department_name/...`) AND legacy columns (`external_id/timestamp/text`, `id/name`), `;` or `,` delimiter, `demo_set="5"|"350"|"500"` (`350` & `500` both load `appeals.csv` 500 v2 rows). When `departments_file` is uploaded or DB has legacy non-`D01..D14` seed on reset, syncs `D01..D14`.
  - `POST /api/appeals/preview`: `{text, building?, room?, author_role?}` → `AppealPreviewOut` + optional `matching_incident` (`{id, title, appeal_count, status, room, building}`) for live mobile composer chips & *"Уже известно (+1)"*.
  - `GET /api/campus/pulse`: public depersonalized list of active mass incidents (`appeal_count >= 3`, non-sensitive) for the mobile Home screen.
  - `POST /api/incidents/{id}/join`: `{author_role?, channel?: "mobile_form", comment?}` → adds a `+1` confirmation appeal directly to an active known incident in < 80 ms without re-clustering the entire DB, increments `appeal_count`, returns `AppealIntakeResult`.
  - `POST /api/appeals/intake`: fast incremental intake (`author_role`, `channel="mobile_form"`, `building`, `room`, `is_anonymous`, `attachment_name`) — matches compatible open incident or creates new one rapidly without re-running LLM over 500 old rows.
  - `GET /api/analytics/executive` & `POST /api/analytics/ask`: adds `by_day` (`2026-11-24..12-09`), `by_channel`, `by_author_role`, `top_rooms`, `recurring_waves`, recognizes all 7 official ChSU buildings in `sql_agent.py`, and answers live rector questions on rooms/waves/channels/conditional routes.

## Post-Audit Sequential Roadmap (1 Task = 1 Fresh Chat via `TASK.md`)
- **`T09` (DONE ✅):** Generalized normalizer/campus (zero dataset hardcoding), fixed PII shield (`Фамилия Имя Отчество`, `И.О. Фамилия`, ChSU street preservation, zero false positives on short adjectives/abbreviations), safety negations & flood/boiling hazards, Ollama (`qwen2.5:7b` default) unknown-appeal classification, 62/62 pytest passed (`F1=0.990`, `routing=1.000`, `safety_recall=1.000`).
- **`T10` (DONE ✅):** Clean `unipulse.db` legacy department pruning, live `priority`/`summary` recomputation on `intake`/`+1 join` + non-blocking Ollama on unknown intake, `campus_pulse` wave deduplication + `time_window_label`, role-safe `role=student` public ticket view, `/api/benchmark/run` on 500-row v2 gold set, real Ollama NL-to-SQL in read-only sandbox + rich offline router (72/72 pytest passed).
- **`T11` (DONE ✅):** Split Next.js into `/` (clean Staff + Rector portal with 2 tabs, `Сотрудник`/`Руководство` role switch, 3 quick filters, 3 primary actions + overflow menu, collapsed-by-default group graph with `D01–D14` codes, aligned 1024px Rector Dashboard + `llm_mode` SQL badge), `/ucomplex`, and `/benchmark` (`tsc --noEmit`, `npm run build`, `npm run lint`, Playwright passed).
- **`T12` (DONE ✅):** Restored authentic `ucomplex.org` layout inside iPhone 17 Pro (`393×852`) on `/ucomplex`, fixed double chevron on all `<select>` controls, added wave dates (`time_window_label`) in Campus Pulse, eliminated `role=staff` calls (`role=student` inside phone, `role=executive` only for outside-the-phone Split-graph), polished Split-graph responsive layout (`tsc --noEmit`, `npm run lint`, `npm run build`, Playwright passed).
