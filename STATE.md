# STATE.md — UniPulse ЧГУ (Single Source of Truth)

> Updated **in place** by Antigravity. Keep compact (< 120 lines). Never create extra `.md` files.

## Status & Deadlines
- **Phase:** ALL MILESTONES DONE (T01–T05, 29/29 pytest + lint + Turbopack build green) → READY FOR 5-MINUTE LIVE DEFENSE!
- **Deadline:** 12 Dec 2026, 09:00 (~39h left; 5-minute live defense on localhost)
- **Hardware:** MacBook Air 16 GB RAM | Python 3.13.5 | Node v24.22.2
- **API & Notifications:** Free Gemini API Key (Google AI Studio) + deterministic local offline fallback (works with Gemini OFF!) + optional Ollama + official **Email notifications (SMTP + Outbox log, NO Telegram)**

## Product Vision & 5-Minute Winning Demo Flow
**UniPulse («Цифровой пульс университета»)** for ЧГУ им. А. А. Кадырова — AI incident intelligence & management decision platform.
1. **Min 0–2 (P0 Gate — 45 pts):** Upload unseen `appeals.csv` → hybrid AI groups `#001+#002+#003` (Room 305 network), keeps `#004` (projector) & `#005` (certificate) separate, separates *FAQ* vs *process delay*, flags single-appeal safety as `CRITICAL`, renders **Evidence Graph** (`React Flow`), lets staff **Confirm / Split / Merge / Route** with live recalculation & CSV/JSON export. **Must pass in < 2 min even with Gemini OFF!**
2. **Min 2–3.5 (P1.1 Originality):** Disputed link `#002` (*"не открывается UComplex — неизвестно, работали ли другие сайты"*) → live clarification via **Demo UComplex** widget (or jury typing *"остальные сайты открывались"*) → live graph & justification update.
3. **Min 3.5–4.5 (P1.2–P1.3):** Official **Email notification** (depersonalized SMTP + Outbox preview) + accelerated SLA escalation → **Executive Dashboard** + SQL AI Agent (*«Какие проблемы повторились после Решено?»*) → **Benchmark tab** (real Precision/Recall/F1 + time saved) + Privacy 3-role view & Provider Switch (`Gemini ↔ Local`).

## Typed Integration Contract (`backend/core/schemas.py` → `backend/api` → `frontend`)
- **Ownership boundary:** `backend/core/` = pure stateless computation (no DB writes). `backend/db/` + `backend/api/` = IDs, SQLite transactions, audit log (`incident_events`), manual-override locking.
- **Core entrypoints:**
  - `analyze_batch(appeals: list[AppealIn], departments: list[DepartmentIn], existing: list[IncidentSummary]) -> BatchAnalysisOut`
  - `reevaluate_clarification(appeal: AppealIn, clarification_text: str, incident: IncidentDetail, departments: list[DepartmentIn]) -> ClarificationOut`
  - `run_benchmark(gold_path: str, departments_path: str) -> BenchmarkOut`
- **Core output schema (example `#001–#005`):**
  - `IncidentDraft`: `{cluster_key, title, is_hypothesis: true, category, intent_type: "incident"|"faq"|"process_delay"|"suggestion", priority: "critical"|"high"|"medium"|"low", is_safety_critical, is_sensitive_conflict, confidence: 0..1, needs_human_review, summary, grouping_rationale, recommended_department_id, recommended_action, rag_sources: [...], links: [AppealLink]}`
  - `AppealLink`: `{external_id, link_reason, similarity_score, is_disputed: bool, disputed_reason: str|None, clarification_question: str|None}` (e.g. `#002`: `is_disputed=true`, `disputed_reason="Совпали аудитория 305 и время (10 мин), но неизвестно, работали ли другие сайты"`, `clarification_question="В ауд. 305 не открывался только UComplex или другие сайты тоже?"`)
- **Idempotent CSV Import (`POST /api/import/csv`) & Reset (`POST /api/demo/reset`):**
  - Supports multipart `appeals_file` (+ optional `departments_file`) OR 1-click demo `?use_demo=true&demo_set=5|350` (`5` → `appeals_demo5.csv`, `350` → `appeals.csv`). `POST /api/demo/reset` clears incidents/appeals while preserving `departments` and `kb_docs`.
  - Deduplication key: `external_id` (if present in CSV, e.g. `#001`) else `sha256(norm_text|timestamp|location)[:16]`.
  - Re-import skips existing keys, never overwrites `locked_by_human=true` incidents, returns `{imported, skipped_duplicates, incidents_created, incidents_updated, pii_redacted_count, llm_mode, elapsed_ms}`.
- **Staff Actions (`POST /api/incidents/{id}/actions`):**
  - Payload: `{action: "confirm"|"split_appeal"|"merge_into"|"route"|"status_change"|"reopen", appeal_id?, target_incident_id?, department_id?, status?, actor_role, note?}`.
  - Sets `locked_by_human=true` on confirm/split/merge/route, recalculates `appeal_count` & `graph`, writes `incident_events` audit row, returns updated `IncidentDetail` (with `graph: {nodes, edges}`).
- **Clarify (`POST /api/appeals/{id}/clarify`):**
  - Payload: `{clarification_text: str, source: "ucomplex_widget"|"staff_edit"}`.
  - Appends clarification to appeal (preserving `appeal.id`), calls `core.reevaluate_clarification(...)`, applies transaction (updates link/justification OR splits into new incident if `action_suggested=="split_to_new"` while preserving locked fields), logs audit event, returns `{action_applied, updated_incident, created_incident?, graph}`.
- **UComplex Widget & KB Endpoints (T03):**
  - `GET /api/kb/suggest?q=<text>&limit=2` → returns `list[RagSource]` via `backend.core.rag.get_kb().search(q, top_k=limit)` for instant self-service chips while typing.
  - `GET /api/appeals/disputed` → returns open disputed appeals (`[{appeal_id, external_id, incident_id, incident_title, text, disputed_reason, clarification_question}]`) so the Demo UComplex widget can prompt the student live.
  - `POST /api/appeals/intake` → JSON `{text, building?, room?, is_anonymous?, source: "ucomplex_widget", attachment_name?}` → runs through `repo.import_appeals(...)` with auto-generated `external_id` (`#UC-...`) and returns `{external_id, incident_id, incident_title, category, priority, intent_type, status, is_safety_critical, rag_sources}`.
- **Email Outbox & Accelerated SLA Endpoints (T04):**
  - `POST /api/incidents/{id}/notify` → `{recipient?, trigger_type?, note?}` → depersonalized official Email (real SMTP when `SMTP_USER`+`SMTP_PASS` set, else `outbox_demo` in SQLite `notifications_outbox`), returns `OutboxEmailOut`.
  - `GET /api/notifications/outbox?incident_id=` → returns `list[OutboxEmailOut]` (newest first).
  - `POST /api/incidents/{id}/sla/simulate` → simulates SLA breach, escalates priority + `needs_human_review=true`, writes `sla_escalation` audit event, dispatches depersonalized escalation email, returns `{incident: IncidentDetail, notification: OutboxEmailOut, sla_note: str}`.
- **Executive Analytics, SQL AI Agent & LLM Provider Endpoints (T05):**
  - `GET /api/settings/llm` & `POST /api/settings/llm` → reads/updates `backend.core.llm_gateway.get_gateway_config()` (`local_fallback` / `gemini` / `ollama`, never returns raw `api_key`).
  - `GET /api/analytics/executive` → aggregated dashboard metrics (categories, departments, top buildings, intents, recurring/reopened incidents, SLA/outbox counts — zero raw appeal texts).
  - `POST /api/analytics/ask` → read-only SQL AI Agent (`{question}` → `{question, answer_summary, sql, columns, rows, llm_mode, row_count}`), strictly `SELECT`-only against read-only SQLite, never queries raw appeal texts, works 100% offline.
- **Error Envelope (all endpoints):** `{"error": {"code": "VALIDATION_ERROR|NOT_FOUND|CONFLICT|LLM_FALLBACK", "message": str, "details": dict}}`.

## Tech Stack & Brand Palette
- **Backend (`backend/`):** Python 3.13 + FastAPI + SQLite (WAL) + **FastEmbed** (`paraphrase-multilingual-MiniLM-L12-v2` ONNX + TF-IDF fallback) + **OpenAI Python SDK** (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` → Gemini / Ollama).
- **Frontend (`frontend/`):** Next.js (App Router) + TypeScript + Tailwind CSS + shadcn/ui + **`@xyflow/react`** (Evidence Graph) + `recharts` + `lucide-react`.
- **Official ЧГУ UniPulse Palette:** `#0B262B` (petrol), `#0F8A7E` (mint), `#F4F7F6` (canvas), `#E6F2EF` (cards), `#F6E4B4` (hypothesis/disputed banner).

## Directory Ownership & Phased Roadmap
- **Antigravity:** `STATE.md`, `TASK.md`, `data/` (`appeals.csv`, `departments.csv`, `kb_regulations.json`, `benchmark_gold.csv`), `backend/core/` (`schemas.py`, `privacy.py`, `normalizer.py`, `clusterer.py`, `llm_gateway.py`, `rag.py`, `evaluator.py`), `backend/requirements.txt`, QA & timed rehearsals.
- **Codex:** `backend/db/`, `backend/api/`, `backend/main.py`, `backend/services/email_notifier.py`, `frontend/` — strictly per `TASK.md`.
- **Task Sequence (1 Codex chat per task):**
  - `T01` (P0): ✅ DONE (`1fa22f5`) — FastAPI + SQLite WAL + CSV import/export + demo 5/350 + reset + actions + clarify.
  - `T02` (P0): ✅ DONE (`1de2e67`) — Next.js UI + Staff Triage Queue + React Flow Evidence Graph + Confirm/Split/Merge/Route + Export.
  - `T03` (P1.1): ✅ DONE (`a89120b`) — Live `#002` clarification + authentic mobile-first Demo UComplex portal + embedded UniPulse widget (text/voice/photo + 2 RAG chips).
  - `T04` (P1.2): ✅ DONE (`ea27eb1`) — Official Email notifications (SMTP + Outbox preview) + accelerated SLA escalation + 3-role privacy switch (`student|staff|executive`).
  - `T05` (P1.3): ✅ DONE — Executive Dashboard (`recharts`) + Read-only SQL AI Agent + Benchmark tab (`F1 94.6%`, 5/5 hard cases) + LLM Provider Switch (`Gemini ↔ Ollama ↔ Local`).
