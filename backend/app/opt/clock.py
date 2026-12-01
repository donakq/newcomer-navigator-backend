"""Student-local dates.

Vercel runs the API in UTC. Plans, deadlines, and the graduation banner use the
calendar date in the student's timezone instead of the server's date.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.config import DEFAULT_TIMEZONE


def zone(tz_name: str | None) -> ZoneInfo:
    """The student's zone, or Pacific Time when the stored value is missing or not a real zone."""
    name = (tz_name or "").strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE)


def user_today(tz_name: str | None) -> date:
    """Today's calendar date in the student's timezone."""
    return datetime.now(zone(tz_name)).date()
