"""Email + code login (PRD F01).

The fixed code 000000 is accepted only when AUTH_ALLOW_MOCK_CODE is explicitly enabled
(local development, tests, and pre-prod if that project sets the flag). Production must
leave the flag unset.

This service does not send email. When the mock code is off, login fails closed instead
of accepting 000000 or any other code.
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Response

from app.config import allow_mock_login
from app.deps import current_session
from app.store import get_store
from app.store.base import SESSION_DAYS
from app.errors import ApiError
from app.schemas.opt import EmailStartRequest, EmailStartResponse, EmailVerifyRequest, EmailVerifyResponse

router = APIRouter(prefix="/api/auth", tags=["auth"])

MOCK_CODE = "000000"
RESEND_AFTER_SECONDS = 60  # PRD F01
CODE_EXPIRES_IN_SECONDS = 10 * 60
LOGIN_UNAVAILABLE = (
    "Sign-in codes can't be sent from this server. "
    "Mock sign-in is off, and no email provider is configured."
)


def _mock_enabled() -> bool:
    # Read at request time so tests can toggle the flag without reloading the app.
    return allow_mock_login()


@router.post("/email/start", response_model=EmailStartResponse)
def email_start(body: EmailStartRequest) -> EmailStartResponse:
    if not _mock_enabled():
        raise ApiError(503, "login_unavailable", LOGIN_UNAVAILABLE)
    return EmailStartResponse(resend_after_seconds=RESEND_AFTER_SECONDS, code_expires_in_seconds=CODE_EXPIRES_IN_SECONDS)


@router.post("/email/verify", response_model=EmailVerifyResponse)
def email_verify(body: EmailVerifyRequest) -> EmailVerifyResponse:
    if not body.tos_accepted:
        raise ApiError(422, "validation_error", "You must accept the terms to continue")
    if not _mock_enabled():
        raise ApiError(503, "login_unavailable", LOGIN_UNAVAILABLE)
    if body.code != MOCK_CODE:
        raise ApiError(401, "invalid_code", "The code is wrong or expired")
    token, is_new = get_store().login(body.email, body.timezone)
    return EmailVerifyResponse(
        token=token,
        expires_at=datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS),
        is_new_user=is_new,
    )


@router.post("/logout", status_code=204, response_class=Response)
def logout(token: str = Depends(current_session)) -> Response:
    get_store().logout(token)
    return Response(status_code=204)
