from fastapi import APIRouter, Depends

from app.store import UserState, get_store
from app.routers.me import current_state, optional_state
from app.ai import assistant
from app.schemas.opt import AssistantFeedbackRequest, AssistantFeedbackResponse, AssistantRequest, AssistantResponse

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.post("/messages", response_model=AssistantResponse)
def send_message(body: AssistantRequest, state: UserState | None = Depends(optional_state)) -> AssistantResponse:
    """Open to signed-out visitors (templates only); signed-in students get the Gemini assistant."""
    return assistant.reply(body, state)


@router.post("/feedback", status_code=201, response_model=AssistantFeedbackResponse)
def send_feedback(body: AssistantFeedbackRequest, state: UserState = Depends(current_state)) -> AssistantFeedbackResponse:
    """Thumbs up / down on an answer, with optional reasons and a short comment."""
    return AssistantFeedbackResponse(id=get_store().add_feedback(state.user_id, body))
