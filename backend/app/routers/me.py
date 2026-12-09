"""Logged-in user's OPT data (PRD 8.3).

Each request loads the user's state from the store, changes it, and saves it with _commit().
A request that fails before _commit() saves nothing.
"""

from fastapi import APIRouter, Depends, Header, Response

from app.analytics import CLIENT_EVENTS, onboarding_props, record
from app.deps import current_session
from app.errors import ApiError
from app.mock import opt_assistant, opt_demo
from app.mock.opt_demo import build_plan, documents, graduation_banner, modules, policy_version, school, source
from app.opt.clock import user_today
from app.opt.content import TaskTemplate, get_content
from app.opt.timeline import StartPreference
from app.store import UserState, get_store
from app.schemas.opt import (
    AnalyticsEvent,
    AnalyticsEventRequest,
    AnalyticsEventsResponse,
    ChecklistResponse,
    DsoDraftRequest,
    DsoDraftResponse,
    HistoryResponse,
    Offer,
    OnboardingRequest,
    OptIntent,
    OptSelection,
    OptSelectionRequest,
    OptSelectionResponse,
    OptSummary,
    OptType,
    Plan,
    ProcessingChoice,
    Profile,
    ProfilePatch,
    ProfilePatchResponse,
    ProfileResponse,
    Stage,
    StageDates,
    StatusRequest,
    StatusResponse,
    SupportStatus,
    TaskDetailResponse,
    TaskPatchRequest,
    TaskPatchResponse,
    TaskStatus,
    TemplateContent,
)

router = APIRouter(prefix="/api/me", tags=["me"])

# PRD F05: dates that must come with a stage.
STAGE_REQUIRED = {Stage.I20_RECEIVED: ["dso_rec_date"], Stage.I765_FILED: ["uscis_receipt_date", "requested_start_date"]}
# What each stage means for the tasks (PRD 5.1): the student has already done these.
STAGE_DONE = {
    Stage.PLANNING: {},
    Stage.I20_REQUESTED: {"T02": TaskStatus.WAITING_EXTERNAL},
    Stage.I20_RECEIVED: {"T02": TaskStatus.COMPLETED, "T03": TaskStatus.COMPLETED},
    Stage.I765_FILED: {t: TaskStatus.COMPLETED for t in ("T02", "T03", "T04", "T05")},
    Stage.APPROVED: {t: TaskStatus.COMPLETED for t in ("T02", "T03", "T04", "T05", "T06")},
}
# Recording one of these dates on a task moves the student to that stage (PRD F07).
DATE_STAGE = {"i20_request_date": Stage.I20_REQUESTED, "dso_rec_date": Stage.I20_RECEIVED,
              "uscis_receipt_date": Stage.I765_FILED}
STAGE_ORDER = list(Stage)
# The stage each date belongs to. Choosing an earlier stage clears the dates of the later ones.
# The I-20 issue date sits with I20_REQUESTED: a student can hold it while the SEVIS date is still
# unconfirmed (I20_RECEIVED requires dso_rec_date), and the timeline uses it as a stand-in for R.
DATE_OWNER_STAGE = {"i20_request_date": Stage.I20_REQUESTED, "dso_rec_date": Stage.I20_RECEIVED,
                    "i20_issue_date": Stage.I20_REQUESTED, "uscis_receipt_date": Stage.I765_FILED,
                    "requested_start_date": Stage.I765_FILED}


def current_state(token: str = Depends(current_session)) -> UserState:
    state = get_store().state_for(token)
    if state is None:
        raise ApiError(401, "unauthenticated", "Your session has expired. Log in again.")
    return state


def optional_state(authorization: str | None = Header(None)) -> UserState | None:
    """Signed-out callers get None; a token that is sent must still be valid."""
    if authorization is None:
        return None
    return current_state(current_session(authorization))


def _profile(state: UserState) -> Profile:
    if state.profile is None:
        raise ApiError(404, "onboarding_required", "Finish onboarding first")
    return state.profile


def _require(body, fields: list[str]) -> None:
    missing = [f for f in fields if getattr(body, f) is None]
    if missing:
        raise ApiError(422, "missing_fields", f"Missing required fields: {', '.join(missing)}")


def _task_or_404(task_id: str) -> TaskTemplate:
    tpl = get_content().tasks.get(task_id)
    if tpl is None:
        raise ApiError(404, "not_found", f"Unknown task {task_id!r}")
    return tpl


def _plan(state: UserState) -> Plan:
    try:
        return build_plan(_profile(state), state.task_statuses, version=state.plan_version)
    except ValueError as e:  # timeline engine rejected the inputs
        raise ApiError(422, "invalid_timeline_input", str(e)) from e


def _apply_stage(state: UserState, stage: Stage) -> None:
    """Mark the tasks a stage implies; never downgrade a task that is already COMPLETED."""
    for task_id, status in STAGE_DONE[stage].items():
        if state.task_statuses.get(task_id) != TaskStatus.COMPLETED:
            state.task_statuses[task_id] = status


def _reopen_tasks_missing_dates(state: UserState, dates: StageDates) -> None:
    """A done or waiting task whose recorded date was cleared goes back to NOT_STARTED."""
    for tpl in get_content().tasks.values():
        needed = [f for f in [*tpl.complete_requires, tpl.waiting_records] if f]
        if needed and any(getattr(dates, f) is None for f in needed) and \
                state.task_statuses.get(tpl.id) in (TaskStatus.COMPLETED, TaskStatus.WAITING_EXTERNAL):
            state.task_statuses.pop(tpl.id)


def _commit(state: UserState, plan_changed: bool = True) -> None:
    """Save the user's state; bump the plan version when anything the plan depends on changed."""
    if plan_changed:
        state.plan_version += 1
    get_store().save(state)


@router.put("/onboarding", response_model=ProfileResponse)
def onboarding(body: OnboardingRequest, state: UserState = Depends(current_state)) -> ProfileResponse:
    chosen = school(body.school_id)
    if chosen is None or chosen.support_status != SupportStatus.SUPPORTED:
        raise ApiError(409, "unsupported_school", "This school is not supported yet")
    content = get_content()
    state.profile = Profile(
        email=state.email, school=chosen, degree_level=body.degree_level, program_end_date=body.program_end_date,
        timezone=state.timezone, opt_selection=None, stage=None, stage_dates=StageDates(), offer=None,
        policy_version=policy_version(content), policy_last_reviewed=content.policy.reviewed_at,
    )
    state.task_statuses = {}
    _commit(state)
    record(state.user_id, "onboarding_completed", onboarding_props(
        body.degree_level.value, body.program_end_date, state.timezone))
    return ProfileResponse(profile=state.profile)


@router.get("/profile", response_model=ProfileResponse)
def get_profile(state: UserState = Depends(current_state)) -> ProfileResponse:
    return ProfileResponse(profile=_profile(state))


@router.patch("/profile", response_model=ProfilePatchResponse)
def patch_profile(body: ProfilePatch, state: UserState = Depends(current_state)) -> ProfilePatchResponse:
    profile = _profile(state)
    changes = body.model_dump(exclude_none=True)
    state.profile = profile.model_copy(update=changes)
    _plan(state)  # a new end date can break saved inputs (e.g. a preferred start outside P+1..P+60)
    _commit(state, plan_changed="program_end_date" in changes)
    for field in changes:
        record(state.user_id, "profile_updated", {"field": field})
    if "program_end_date" in changes and changes["program_end_date"] != profile.program_end_date:
        record(state.user_id, "timeline_inputs_changed", {"field": "program_end_date"})
    return ProfilePatchResponse(profile=state.profile, plan_version=state.plan_version)


@router.delete("", status_code=204, response_class=Response)
def delete_account(token: str = Depends(current_session), state: UserState = Depends(current_state)) -> Response:
    record(state.user_id, "account_deleted", {})
    get_store().delete_user(token)
    return Response(status_code=204)


@router.post("/reset", status_code=204, response_class=Response)
def reset(state: UserState = Depends(current_state)) -> Response:
    """Start over: the current plan goes to history and the user is back at onboarding."""
    get_store().reset(state)
    return Response(status_code=204)


@router.get("/history", response_model=HistoryResponse)
def history(state: UserState = Depends(current_state)) -> HistoryResponse:
    return HistoryResponse(entries=get_store().history(state.user_id))


@router.post("/history/{entry_id}/restore", response_model=ProfileResponse)
def restore(entry_id: str, state: UserState = Depends(current_state)) -> ProfileResponse:
    """Make an archived plan current again; the plan that was current goes to history."""
    if not get_store().restore(state, entry_id):
        raise ApiError(404, "not_found", "That past plan was not found")
    return ProfileResponse(profile=_profile(state))


@router.get("/checklist", response_model=ChecklistResponse)
def checklist(state: UserState = Depends(current_state)) -> ChecklistResponse:
    profile = _profile(state)
    plan = _plan(state)
    done = [t for t in plan.tasks if t.status == TaskStatus.COMPLETED]
    upcoming = next((t for t in plan.tasks if t.status not in (TaskStatus.COMPLETED, TaskStatus.BLOCKED)), None)
    return ChecklistResponse(
        situation=profile,
        graduation_banner=graduation_banner(
            profile.program_end_date, user_today(profile.timezone), profile.stage_dates.dso_rec_date
        ),
        modules=modules(),
        opt_summary=OptSummary(
            started=profile.opt_selection is not None,
            progress=len(done) / len(plan.tasks),
            next_task_id=upcoming.id if upcoming else None,
        ),
    )


@router.put("/opt-selection", response_model=OptSelectionResponse)
def opt_selection(body: OptSelectionRequest, state: UserState = Depends(current_state)) -> OptSelectionResponse:
    profile = _profile(state)
    if body.opt_intent != OptIntent.AFTER_GRADUATION or not body.first_time_at_level:
        raise ApiError(422, "out_of_scope", "v1 only supports a first-time post-completion OPT application")
    selection = OptSelection(opt_intent=body.opt_intent, first_time_at_level=True, opt_type=OptType.POST_COMPLETION)
    # The stage stays unanswered (None) until the student picks it, so /setup can resume at that step.
    state.profile = profile.model_copy(update={"opt_selection": selection})
    state.task_statuses["T01"] = TaskStatus.COMPLETED  # Select OPT is how T01 gets done
    _commit(state)
    record(state.user_id, "opt_selected", {
        "opt_intent": body.opt_intent.value, "first_time_at_level": body.first_time_at_level})
    return OptSelectionResponse(opt_type=OptType.POST_COMPLETION)


@router.put("/status", response_model=StatusResponse)
def status(body: StatusRequest, state: UserState = Depends(current_state)) -> StatusResponse:
    profile = _profile(state)
    _require(body, STAGE_REQUIRED.get(body.stage, []))
    later = [f for f, s in DATE_OWNER_STAGE.items() if STAGE_ORDER.index(s) > STAGE_ORDER.index(body.stage)]
    dates = StageDates(**body.model_dump(exclude={"stage", *later}))
    state.profile = profile.model_copy(update={"stage": body.stage, "stage_dates": dates})
    _reopen_tasks_missing_dates(state, dates)
    _apply_stage(state, body.stage)
    _commit(state)
    if dates.dso_rec_date != profile.stage_dates.dso_rec_date:
        record(state.user_id, "timeline_inputs_changed", {"field": "dso_rec_date"})
    record(state.user_id, "status_saved", {"stage": body.stage.value})
    return StatusResponse(stage=body.stage, stage_dates=dates)


@router.put("/offer", response_model=Offer)
def offer(body: Offer, state: UserState = Depends(current_state)) -> Offer:
    profile = _profile(state)
    if body.has_offer:
        _require(body, ["offer_start_date"])
    else:
        _require(body, ["start_preference"])
        if body.start_preference == StartPreference.SPECIFIC_DATE:
            _require(body, ["preferred_start_date"])
    previous_start = profile.offer.offer_start_date if profile.offer else None
    state.profile = profile.model_copy(update={"offer": body})
    plan = _plan(state)  # reject inputs the timeline engine can't use, before keeping them
    _commit(state)
    if body.has_offer and body.offer_start_date != previous_start:
        record(state.user_id, "timeline_inputs_changed", {"field": "offer_start_date"})
    record(state.user_id, "timeline_generated", {
        "branch": plan.branch, "risk_labels": [r.value for r in plan.risk_labels]})
    return body


@router.put("/processing-times", response_model=ProcessingChoice)
def processing_times(body: ProcessingChoice, state: UserState = Depends(current_state)) -> ProcessingChoice:
    """The student's own processing-time estimates, each within the official range shown on the Timeline."""
    profile = _profile(state)
    ranges = {p.id: p for p in opt_demo.processing_times(profile)}
    for field, value in body.model_dump(exclude_none=True).items():
        r = ranges[field]
        if not r.min <= value <= r.max:
            raise ApiError(422, "out_of_range", f"{field} must be between {r.min} and {r.max}")
    state.profile = profile.model_copy(update={"processing": body})
    _commit(state)
    return body


@router.post("/opt-plan/archive", status_code=204, response_class=Response)
def archive_opt_plan(state: UserState = Depends(current_state)) -> Response:
    """Home → Change OPT selection (PRD QA28): keep the old plan in history and stop showing it."""
    _profile(state)
    get_store().archive_opt_plan(state)
    return Response(status_code=204)


@router.post("/opt-plan/generate", response_model=Plan)
def generate_plan(state: UserState = Depends(current_state)) -> Plan:
    _commit(state)
    plan = _plan(state)
    record(state.user_id, "timeline_generated", {
        "branch": plan.branch, "risk_labels": [r.value for r in plan.risk_labels]})
    return plan


@router.get("/opt-plan", response_model=Plan)
def get_plan(state: UserState = Depends(current_state)) -> Plan:
    return _plan(state)


@router.get("/tasks/{task_id}", response_model=TaskDetailResponse)
def task_detail(task_id: str, state: UserState = Depends(current_state)) -> TaskDetailResponse:
    tpl = _task_or_404(task_id)
    task = next(t for t in _plan(state).tasks if t.id == task_id)
    return TaskDetailResponse(
        task=task,
        template_content=TemplateContent(steps=tpl.steps, documents=documents(task_id)),
        sources=[source(s) for s in tpl.source_ids],
        field_hints=get_content().policy.field_hints,
    )


@router.patch("/tasks/{task_id}", response_model=TaskPatchResponse)
def patch_task(task_id: str, body: TaskPatchRequest, state: UserState = Depends(current_state)) -> TaskPatchResponse:
    tpl = _task_or_404(task_id)
    profile = _profile(state)
    current = next(t for t in _plan(state).tasks if t.id == task_id)
    if current.status == TaskStatus.BLOCKED and body.status:
        names = ", ".join(f'"{get_content().tasks[t].title}"' for t in current.blocked_by)  # names, not codes
        raise ApiError(409, "task_blocked", f"Finish {names} first")
    previous = state.task_statuses.get(task_id, TaskStatus.NOT_STARTED)
    dates = profile.stage_dates.model_copy(update=body.model_dump(exclude={"status"}, exclude_none=True))
    if body.status == TaskStatus.COMPLETED:
        _require(dates, tpl.complete_requires)  # already-saved dates count
    stage = profile.stage or Stage.PLANNING
    for field, field_stage in DATE_STAGE.items():
        if getattr(body, field) and STAGE_ORDER.index(field_stage) > STAGE_ORDER.index(stage):
            stage = field_stage
    if stage != (profile.stage or Stage.PLANNING):
        _apply_stage(state, stage)  # same effect as choosing that stage on Status
    state.profile = profile.model_copy(update={"stage_dates": dates, "stage": stage})
    if body.status:
        state.task_statuses[task_id] = body.status
    _commit(state)
    if dates.dso_rec_date != profile.stage_dates.dso_rec_date:
        record(state.user_id, "timeline_inputs_changed", {"field": "dso_rec_date"})
    if body.status and body.status != previous:
        record(state.user_id, "task_status_changed", {
            "task_id": task_id, "from_status": previous.value, "to_status": body.status.value})
    plan = _plan(state)
    return TaskPatchResponse(task=next(t for t in plan.tasks if t.id == task_id), plan_version=plan.version)


@router.post("/dso-drafts", response_model=DsoDraftResponse)
def dso_draft(body: DsoDraftRequest, state: UserState = Depends(current_state)) -> DsoDraftResponse:
    record(state.user_id, "draft_generated", {"question_type": body.question_type.value})
    return opt_assistant.draft(body, _profile(state))


@router.post("/events", status_code=204, response_class=Response)
def post_event(body: AnalyticsEventRequest, state: UserState = Depends(current_state)) -> Response:
    """UI-only events (opening a panel, copying a draft). The server drops anything that is not a category."""
    if body.name not in CLIENT_EVENTS:
        raise ApiError(422, "validation_error", "Unknown analytics event")
    record(state.user_id, body.name, body.props)
    return Response(status_code=204)


@router.get("/events", response_model=AnalyticsEventsResponse)
def list_events(state: UserState = Depends(current_state)) -> AnalyticsEventsResponse:
    rows = get_store().events(state.user_id)
    return AnalyticsEventsResponse(events=[
        AnalyticsEvent(name=row.name, props=row.props, created_at=row.created_at) for row in rows
    ])
