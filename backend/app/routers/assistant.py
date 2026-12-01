from fastapi import APIRouter, Depends

from app.analytics import record
from app.store import UserState, get_store
from app.routers.me import current_state, optional_state
from app.mock import opt_assistant
from app.mock.opt_demo import build_plan
from app.schemas.opt import AssistantFeedbackRequest, AssistantFeedbackResponse, AssistantRequest, AssistantResponse

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.post("/messages", response_model=AssistantResponse)
def send_message(body: AssistantRequest, state: UserState | None = Depends(optional_state)) -> AssistantResponse:
    """Open to signed-out visitors on the landing page. Sign-in and onboarding do not show the widget.
    Signed-in students also get their date-engine plan passed to step 2."""
    profile = state.profile if state else None
    plan = None
    if profile is not None:
        try:
            plan = build_plan(profile, state.task_statuses, version=state.plan_version)
        except ValueError:  # the date engine rejected the inputs; step 2 answers without a plan
            plan = None
    reply = opt_assistant.reply(body, profile, plan)
    if state is not None:
        record(state.user_id, "ai_message_sent", {
            "intent": reply.intent.value if reply.intent else None,
            "scope": reply.scope.value,
            "language": reply.language,
            "page": body.current_page,
        })
    return reply


@router.post("/feedback", status_code=201, response_model=AssistantFeedbackResponse)
def send_feedback(body: AssistantFeedbackRequest, state: UserState = Depends(current_state)) -> AssistantFeedbackResponse:
    """Thumbs up / down on an answer, with optional reasons and a short comment."""
    record(state.user_id, "ai_feedback", {
        "intent": body.intent.value if body.intent else None, "value": body.rating.value})
    return AssistantFeedbackResponse(id=get_store().add_feedback(state.user_id, body))
