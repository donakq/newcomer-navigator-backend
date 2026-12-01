"""Plan 'today' follows the student's timezone, including across a UTC date boundary."""

from datetime import date, datetime, timezone

from app.mock.opt_demo import build_plan, demo_profile
from app.opt.clock import user_today
from app.schemas.opt import Offer

# 06:30 UTC on 2026-06-16 is still 2026-06-15 in Pacific Time (PDT, UTC-7).
UTC_MORNING = datetime(2026, 6, 16, 6, 30, tzinfo=timezone.utc)
# 16:00 UTC on 2026-06-15 is already 2026-06-16 in Tokyo.
UTC_AFTERNOON = datetime(2026, 6, 15, 16, 0, tzinfo=timezone.utc)
# P-90 lands on 2026-06-16, so the window opens on the UTC date and not yet on the Pacific date.
PROGRAM_END = date(2026, 9, 14)


def _freeze(monkeypatch, moment: datetime) -> None:
    real = datetime

    class Frozen(real):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return moment.replace(tzinfo=None)
            return moment.astimezone(tz)

    monkeypatch.setattr("app.opt.clock.datetime", Frozen)


def test_user_today_crosses_the_pacific_date_boundary(monkeypatch):
    _freeze(monkeypatch, UTC_MORNING)
    assert user_today("UTC") == date(2026, 6, 16)
    assert user_today("America/Los_Angeles") == date(2026, 6, 15)
    assert user_today("America/New_York") == date(2026, 6, 16)  # 02:30 EDT, same UTC date


def test_user_today_crosses_the_tokyo_date_boundary(monkeypatch):
    _freeze(monkeypatch, UTC_AFTERNOON)
    assert user_today("UTC") == date(2026, 6, 15)
    assert user_today("Asia/Tokyo") == date(2026, 6, 16)


def test_missing_or_invalid_timezone_falls_back_to_pacific(monkeypatch):
    _freeze(monkeypatch, UTC_MORNING)
    for name in (None, "", "   ", "Not/AZone"):
        assert user_today(name) == date(2026, 6, 15)


def test_plan_window_uses_the_student_date_not_utc(monkeypatch):
    _freeze(monkeypatch, UTC_MORNING)
    pacific = _profile("America/Los_Angeles")
    utc = _profile("UTC")
    assert build_plan(pacific).window == "NOT_OPEN"
    assert build_plan(utc).window == "OPEN"


def test_plan_and_banner_follow_the_timezone_stored_at_login(client, monkeypatch):
    _freeze(monkeypatch, UTC_MORNING)
    pacific = _login(client, "America/Los_Angeles")
    utc = _login(client, "UTC")
    assert _window(client, pacific) == "NOT_OPEN"
    assert _banner_kind(client, pacific) == "NOT_OPEN"
    assert _window(client, utc) == "OPEN"
    assert _banner_kind(client, utc) == "OPEN"


def _profile(tz: str):
    profile = demo_profile()
    profile.timezone = tz
    profile.program_end_date = PROGRAM_END
    profile.offer = Offer(has_offer=False)
    return profile


def _login(client, tz: str) -> dict[str, str]:
    local = tz.split("/")[-1].lower()
    body = {"email": f"{local}@uw.edu", "code": "000000", "tos_accepted": True, "timezone": tz}
    token = client.post("/api/auth/email/verify", json=body).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    created = client.put(
        "/api/me/onboarding",
        json={"school_id": "uw", "program_end_date": PROGRAM_END.isoformat(), "degree_level": "MASTER"},
        headers=headers,
    )
    assert created.status_code == 200
    assert created.json()["profile"]["timezone"] == tz
    return headers


def _window(client, headers) -> str:
    return client.get("/api/me/opt-plan", headers=headers).json()["window"]


def _banner_kind(client, headers) -> str:
    return client.get("/api/me/checklist", headers=headers).json()["graduation_banner"]["kind"]
