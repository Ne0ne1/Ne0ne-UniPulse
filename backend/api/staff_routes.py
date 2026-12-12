"""Staff and executive workspace endpoints."""

import asyncio
import json
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from backend.core import llm_gateway, security
from backend.core.schemas import (
    CaseAskAiOut,
    CaseAskAiRequest,
    DraftReplyOut,
    DraftReplyRequest,
    StaffAuthOptions,
    StaffCaseDetail,
    StaffCaseFilter,
    StaffCaseItem,
    StaffClarificationOut,
    StaffClarificationRequest,
    StaffCompleteOut,
    StaffCompleteRequest,
    StaffHelpOut,
    StaffHelpRequest,
    StaffLoginRequest,
    StaffMyCases,
    StaffPeriod,
    StaffPostCloseOut,
    StaffPostCloseRequest,
    StaffProfile,
    StaffQueue,
    StaffSessionOut,
    StaffTeamOverview,
)
from backend.db.database import OFFICIAL_DEPARTMENT_IDS
from backend.db.repository import DIRECTOR_SCOPE, DIRECTION_SCOPES, STAFF_DEMO_PRESETS, Repository, WorkflowError
from backend.services.live_events import KEEPALIVE_SECONDS

router = APIRouter(prefix="/staff", tags=["staff"])


def repository(request: Request) -> Repository:
    return request.app.state.repository


Repo = Annotated[Repository, Depends(repository)]
SessionHeader = Annotated[str | None, Header(alias="X-Staff-Session")]


def current_profile(repo: Repo, response: Response, token: SessionHeader = None) -> StaffProfile:
    response.headers["Cache-Control"] = "no-store"
    return repo.staff_profile(token)


Profile = Annotated[StaffProfile, Depends(current_profile)]


@router.get("/auth/options")
def options(repo: Repo) -> StaffAuthOptions:
    return StaffAuthOptions(
        departments=repo.staff_departments(),
        executive_roles=[
            {"role": "director", "name": "Директор института", "scope_department_ids": DIRECTOR_SCOPE,
             "description": "Учебные и студенческие подразделения и конфиденциальные обращения директору."},
            {"role": "vice_rector", "name": "Проректор", "scope_department_ids": DIRECTION_SCOPES["infrastructure"],
             "description": "Подразделения выбранного направления и обращения этого уровня.",
             "default_direction": "infrastructure",
             "directions": [
                 {"id": "infrastructure", "name": "Инфраструктура и эксплуатация",
                  "description": "ИТ, сети, капремонт, общежитие и объекты питания",
                  "scope_department_ids": DIRECTION_SCOPES["infrastructure"]},
                 {"id": "finance", "name": "Финансы и администрирование",
                  "description": "Финансовые и административные подразделения.",
                  "scope_department_ids": DIRECTION_SCOPES["finance"]},
             ]},
            {"role": "rector", "name": "Ректор", "scope_department_ids": sorted(OFFICIAL_DEPARTMENT_IDS),
             "description": "Все подразделения и конфиденциальные обращения всех уровней."},
        ],
        demo_presets=STAFF_DEMO_PRESETS,
    )


@router.post("/auth/login")
def login(payload: StaffLoginRequest, repo: Repo, response: Response) -> StaffSessionOut:
    response.headers["Cache-Control"] = "no-store"
    return StaffSessionOut.model_validate(repo.staff_login(payload))


@router.get("/auth/me")
def me(profile: Profile) -> StaffProfile:
    return profile


@router.post("/auth/logout")
def logout(repo: Repo, profile: Profile, token: SessionHeader = None):
    repo.staff_logout(token)
    return {"status": "ok"}


@router.get("/queue", response_model=StaffQueue)
def queue(repo: Repo, profile: Profile, department_id: str | None = None):
    return repo.staff_queue(profile, department_id)


@router.get("/my-cases", response_model=StaffMyCases)
def my_cases(repo: Repo, profile: Profile):
    return repo.staff_my_cases(profile)


@router.get("/cases/{incident_id}")
def case_detail(incident_id: int, repo: Repo, profile: Profile) -> StaffCaseDetail:
    return repo.staff_case_detail(incident_id, profile)


@router.post("/cases/{incident_id}/claim", response_model=StaffCaseDetail)
def claim(incident_id: int, repo: Repo, profile: Profile):
    try:
        return repo.staff_claim(incident_id, profile)
    except WorkflowError as error:
        if error.code != "CASE_ALREADY_CLAIMED":
            raise
        return JSONResponse({
            "detail": str(error),
            "assigned_to_name": error.details["assigned_to_name"],
            "error": {"code": error.code, "message": str(error), "details": error.details},
        }, status_code=409, headers={"Cache-Control": "no-store"})


@router.post("/cases/{incident_id}/help")
def help_request(incident_id: int, payload: StaffHelpRequest, repo: Repo, profile: Profile) -> StaffHelpOut:
    return repo.staff_help(incident_id, profile, payload)


@router.post("/cases/{incident_id}/ask-ai")
def ask_case_ai(incident_id: int, payload: CaseAskAiRequest, repo: Repo, profile: Profile) -> CaseAskAiOut:
    case = repo.staff_case_detail(incident_id, profile)
    if not repo.rate_limiter.allow(profile.user_id, "staff_case_ai"):
        raise WorkflowError(429, "VALIDATION_ERROR", security.RATE_MESSAGE)
    if blocked := security.check_input(payload.question):
        raise WorkflowError(422, "VALIDATION_ERROR", blocked.user_message)
    return llm_gateway.answer_case_question(payload.question, case)


@router.post("/cases/{incident_id}/release")
def release(incident_id: int, repo: Repo, profile: Profile) -> StaffCaseDetail:
    return repo.release_case(incident_id, profile)


@router.post("/cases/{incident_id}/draft-reply")
def draft_reply(incident_id: int, payload: DraftReplyRequest, repo: Repo, profile: Profile) -> DraftReplyOut:
    repo.verify_draft_access(incident_id, profile)
    if not repo.rate_limiter.allow(profile.user_id, "staff_draft_reply"):
        raise WorkflowError(429, "VALIDATION_ERROR", security.RATE_MESSAGE)
    if blocked := security.check_input(payload.staff_notes):
        raise WorkflowError(422, "VALIDATION_ERROR", blocked.user_message)
    return llm_gateway.draft_applicant_reply(payload.staff_notes)


@router.post("/cases/{incident_id}/complete")
def complete(incident_id: int, payload: StaffCompleteRequest, repo: Repo, profile: Profile) -> StaffCompleteOut:
    return repo.staff_complete(incident_id, profile, payload)


@router.post("/cases/{incident_id}/post-close", response_model=StaffPostCloseOut)
def post_close(incident_id: int, payload: StaffPostCloseRequest, repo: Repo, profile: Profile):
    return repo.staff_post_close(incident_id, profile, payload)


@router.post("/cases/{incident_id}/request-clarification", response_model=StaffClarificationOut)
def request_clarification(incident_id: int, payload: StaffClarificationRequest, repo: Repo, profile: Profile):
    return repo.staff_request_clarification(incident_id, profile, payload)


@router.get("/executive/team", response_model=StaffTeamOverview)
def executive_team(repo: Repo, profile: Profile, period: StaffPeriod = "all"):
    return repo.staff_executive_team(profile, period)


@router.get("/executive/inbox", response_model=list[StaffCaseItem])
def executive_inbox(repo: Repo, profile: Profile):
    return repo.staff_executive_inbox(profile)


@router.get("/executive/cases", response_model=list[StaffCaseItem])
def executive_cases(
    repo: Repo, profile: Profile,
    period: StaffPeriod = "all",
    ids: Annotated[list[str] | None, Query()] = None,
    case_filter: Annotated[StaffCaseFilter | None, Query(alias="filter")] = None,
    unit_id: Annotated[str | None, Query(max_length=32)] = None,
    category: Annotated[str | None, Query(max_length=120)] = None,
):
    try:
        tokens = [value.strip() for group in ids or [] for value in group.split(",")]
        case_ids = {int(value) for value in tokens}
        if len(tokens) > 500 or any(value <= 0 for value in case_ids):
            raise ValueError
    except ValueError:
        raise WorkflowError(422, "VALIDATION_ERROR", "Укажите номера дел через запятую.") from None
    return repo.staff_executive_cases(profile, period, case_ids, case_filter, unit_id, category)


@router.get("/stream")
async def stream(repo: Repo, token: SessionHeader = None, staff_session: str | None = None):
    token = token or staff_session
    profile = await run_in_threadpool(repo.staff_profile, token)

    async def events():
        with repo.live_events.subscribe(profile) as subscription:
            yield ": connected\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(subscription.get(), timeout=KEEPALIVE_SECONDS)
                except TimeoutError:
                    event = None
                try:
                    await run_in_threadpool(repo.staff_profile, token)
                except WorkflowError as error:
                    if error.status != 401:
                        raise
                    break
                if event is None:
                    yield ": keepalive\n\n"
                else:
                    if profile.building_scope is not None and not await run_in_threadpool(
                        repo.staff_event_matches_building, event.incident_id, profile.building_scope,
                    ):
                        continue
                    payload = json.dumps({"incident_id": event.incident_id})
                    yield f"event: {event.name}\ndata: {payload}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
