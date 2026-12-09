"""Product analytics (PRD 8.6).

Events store categories, buckets and counts. They never store a date value, an email address,
message text, a draft, or a conversation.
"""

import re
from datetime import date
from typing import Any

from app.opt.clock import user_today

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Props each event is allowed to keep. Anything else is dropped.
EVENT_PROPS: dict[str, set[str]] = {
    "onboarding_completed": {"degree_level", "months_to_graduation_bucket"},
    "opt_plan_started": set(),
    "opt_selected": {"opt_intent", "first_time_at_level"},
    "status_saved": {"stage"},
    "timeline_generated": {"branch", "risk_labels"},
    "timeline_inputs_changed": {"field"},
    "task_opened": {"task_id"},
    "task_status_changed": {"task_id", "from_status", "to_status"},
    "coming_soon_clicked": {"module"},
    "ai_message_sent": {"intent", "scope", "language", "page"},
    "ai_feedback": {"intent", "value"},
    "contact_panel_opened": {"entry"},
    "draft_generated": {"question_type"},
    "draft_used": {"question_type", "action"},
    "profile_updated": {"field"},
    "account_deleted": set(),
}

# The browser may report these. The rest are recorded by the API that performed the action.
CLIENT_EVENTS = {
    "opt_plan_started",
    "task_opened",
    "coming_soon_clicked",
    "contact_panel_opened",
    "draft_used",
}

_ENTRIES = {"widget", "task", "escalation"}
_DRAFT_ACTIONS = {"copy", "open_mail", "official_form"}
_QUESTION_TYPES = {"CONFIRM_DATES", "I20_STATUS", "DOCUMENTS", "RFE_OR_DENIAL", "OTHER"}
_FIELDS = {"program_end_date", "dso_rec_date", "offer_start_date", "degree_level"}
_BUCKETS = {"0_or_past", "1_to_3", "4_to_6", "7_to_12", "over_12"}


def months_to_graduation_bucket(program_end: date, today: date) -> str:
    """How far graduation is, as a bucket. The date itself is not stored."""
    months = (program_end.year - today.year) * 12 + (program_end.month - today.month)
    if program_end.day < today.day:
        months -= 1
    if months <= 0:
        return "0_or_past"
    if months <= 3:
        return "1_to_3"
    if months <= 6:
        return "4_to_6"
    if months <= 12:
        return "7_to_12"
    return "over_12"


def _clean(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if hasattr(value, "value"):
        return _clean(value.value)
    if isinstance(value, str):
        if DATE_RE.fullmatch(value) or "@" in value or len(value) > 64:
            return None
        return value
    if isinstance(value, list):
        items = []
        for item in value[:12]:
            cleaned = _clean(item)
            if isinstance(cleaned, (str, int, bool)):
                items.append(cleaned)
        return items
    return None


def _allowed_value(name: str, key: str, value: Any) -> bool:
    if name == "contact_panel_opened" and key == "entry":
        return value in _ENTRIES
    if name == "draft_used" and key == "action":
        return value in _DRAFT_ACTIONS
    if name in ("draft_generated", "draft_used") and key == "question_type":
        return value in _QUESTION_TYPES
    if name == "timeline_inputs_changed" and key == "field":
        return value in ("program_end_date", "dso_rec_date", "offer_start_date")
    if name == "profile_updated" and key == "field":
        return value in _FIELDS
    if name == "onboarding_completed" and key == "months_to_graduation_bucket":
        return value in _BUCKETS
    if name == "task_opened" and key == "task_id":
        return isinstance(value, str) and value.startswith("T") and value[1:].isdigit()
    if name == "task_status_changed" and key == "task_id":
        return isinstance(value, str) and value.startswith("T") and value[1:].isdigit()
    return True


def sanitize(name: str, props: dict[str, Any] | None) -> dict[str, Any]:
    allowed = EVENT_PROPS.get(name)
    if allowed is None:
        raise ValueError(name)
    cleaned: dict[str, Any] = {}
    for key, value in (props or {}).items():
        if key not in allowed:
            continue
        value = _clean(value)
        if value is None or not _allowed_value(name, key, value):
            continue
        cleaned[key] = value
    return cleaned


def record(user_id: str | None, name: str, props: dict[str, Any] | None = None) -> None:
    from app.store import get_store

    get_store().record_event(user_id, name, sanitize(name, props))


def onboarding_props(degree_level: str, program_end: date, timezone: str) -> dict[str, Any]:
    return {
        "degree_level": degree_level,
        "months_to_graduation_bucket": months_to_graduation_bucket(program_end, user_today(timezone)),
    }
