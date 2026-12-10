# TASK.md — Current Assignment for Codex

> Overwritten in place for every new task. Never duplicate into `TASK_01.md`, `TASK_02.md`, etc.

- **Task ID:** T01 (P0 Backend API + SQLite Persistence)
- **Recommended Reasoning Effort:** `medium`
- **Status:** `READY_FOR_CODEX`

## Objective
Build the FastAPI server (`backend/main.py`), SQLite persistence layer (`backend/db/`), and P0 REST endpoints (`backend/api/`) implementing the exact contracts in `STATE.md` and `backend/core/schemas.py`.

## Allowed Scope (Files / Folders Codex May Touch)
- `backend/main.py`
- `backend/db/**` (create `database.py`, `repository.py`, `__init__.py`)
- `backend/api/**` (create `routes.py`, `__init__.py`)
- `backend/tests/test_api_p0.py` (optional pytest API smoke tests)
- **DO NOT touch** `backend/core/**`, `data/**`, `backend/requirements.txt`, or `STATE.md`.

## Requirements & Contracts
1. **Import typed schemas** directly from `backend.core.schemas` (already created!).
2. **Core integration:** Call `backend.core.pipeline` functions (being built in parallel by Antigravity with exact signatures):
   - `analyze_batch(appeals: list[AppealIn], departments: list[DepartmentIn], existing: list[IncidentSummary]) -> BatchAnalysisOut`
   - `reevaluate_clarification(appeal: AppealIn, clarification_text: str, incident: IncidentDetail, departments: list[DepartmentIn]) -> ClarificationOut`
   - `build_evidence_graph(incident_title, category, building, room, dept_name, is_critical, appeals_with_links) -> EvidenceGraph`
   - `run_benchmark(gold_path: str, departments_path: str) -> BenchmarkOut`
   - If `backend.core.pipeline` is not yet finished while you write, import cleanly or guard gracefully so your module loads cleanly once `pipeline.py` lands.
3. **SQLite (`backend/db/`):**
   - WAL mode, tables: `departments`, `appeals`, `incidents`, `incident_appeals`, `incident_events`, `kb_docs`.
   - Auto-load default `data/departments.csv` on startup if `departments` table is empty.
   - **Idempotent CSV import:** Deduplicate on `dedup_key` (`external_id` if present else sha256). Skip existing appeals; never overwrite `locked_by_human=1` incidents.
   - **Manual actions (`POST /api/incidents/{id}/actions`):** Support `confirm`, `split_appeal`, `merge_into`, `route`, `status_change`, `reopen`, `escalate`. Set `locked_by_human=1` on confirm/split/merge/route, recalculate `appeal_count`, rebuild `graph`, write `incident_events` audit log, return `IncidentDetail`.
   - **Clarify (`POST /api/appeals/{id}/clarify`):** Preserve `appeal.id`, store `clarification_answer`, apply `ClarificationOut` in a transaction (update link OR split into a new incident if `action_suggested=="split_to_new"`), write audit event, return `ClarificationResponse`.
   - **Role-filtered read (`GET /api/incidents/{id}?role=student|staff|executive`):**
     - `staff`: full appeals & redacted_text.
     - `executive`: hides raw text of sensitive/anonymous appeals, shows counts, rationale, status, `role_notice`.
     - `student`: shows only status/summary, hides other users' messages, adds `role_notice`.
4. **Endpoints in `backend/api/routes.py`:**
   - `GET /api/health`
   - `GET /api/departments`
   - `POST /api/import/csv` (accepts multipart `appeals_file` + optional `departments_file`, OR query `?use_demo=true` to load `data/appeals.csv` in 1 click!)
   - `GET /api/incidents` (filters: `category`, `priority`, `status`, `intent_type`, `department_id`, `only_groups`, `search`)
   - `GET /api/incidents/{id}?role=staff`
   - `POST /api/incidents/{id}/actions`
   - `POST /api/appeals/{id}/clarify`
   - `GET /api/analytics/summary`
   - `GET /api/benchmark/run`
   - `GET /api/export/incidents?format=csv|json` (returns downloadable CSV/JSON)
   - Consistent `ErrorEnvelope` JSON on all 4xx/5xx errors.
   - CORS enabled for `http://localhost:3000`.

## Acceptance Criteria
- `uvicorn backend.main:app --port 8000` starts cleanly with zero errors.
- All endpoints match `backend/core/schemas.py` and return valid JSON / `ErrorEnvelope`.
- Re-importing the same CSV returns `skipped_duplicates > 0` and `imported == 0`.

## Handoff (Codex Updates Only This Section — Max 5 Bullets)
- T01 implemented. FastAPI uses the shared schemas and core pipeline. SQLite WAL persists imports, staff actions, clarification and audit history.
- Offline demo imported 350 appeals in about 2 seconds. Re-import returned `imported=0` and `skipped_duplicates=350`.
- Verified Uvicorn startup and HTTP 200 on `/api/health`. Start with `.venv/bin/python -m uvicorn backend.main:app --port 8000`.
- All 8 backend tests passed. Verify with `.venv/bin/python -B -m pytest -p no:cacheprovider -q backend/tests`.
