"""Checklist banner uses the same I-765 last day as the date engine: min(P+60, R+30)."""

from datetime import date

import pytest

from app.mock.opt_demo import demo_params, graduation_banner
from app.opt.timeline import TOO_EARLY_DAYS, TimelineInput, WindowStatus, compute_timeline, window_status
from app.schemas.opt import BannerKind

P = date(2026, 6, 15)
R = date(2026, 7, 1)
P60 = date(2026, 8, 14)  # P + 60
R30 = date(2026, 7, 31)  # R + 30


def test_banner_closes_on_earlier_of_p60_and_r30():
    banner = graduation_banner(P, date(2026, 6, 1), R)
    assert banner.window_closes_on == R30
    assert banner.window_opens_on == date(2026, 3, 17)  # P - 90


def test_banner_matches_engine_n4_when_r_is_known():
    today = date(2026, 6, 1)
    banner = graduation_banner(P, today, R)
    result = compute_timeline(
        TimelineInput(program_end=P, today=today, has_offer=False, dso_rec=R),
        demo_params_for(P),
    )
    assert banner.window_closes_on == result.node("N4").date == R30


def test_banner_stays_p60_when_r_is_unknown():
    banner = graduation_banner(P, date(2026, 6, 1))
    assert banner.window_closes_on == P60


def test_banner_ignores_i20_issue_date_until_r_is_known(client, auth):
    """An I-20 Date Issued is not the SEVIS recommendation, so the partial window stays P+60."""
    _set_program_end(client, auth)
    client.put(
        "/api/me/status",
        json={"stage": "I20_REQUESTED", "i20_issue_date": "2026-07-01"},
        headers=auth,
    )
    banner = client.get("/api/me/checklist", headers=auth).json()["graduation_banner"]
    assert banner["window_closes_on"] == P60.isoformat()


def test_checklist_banner_uses_r_plus_30(client, auth):
    _set_program_end(client, auth)
    client.put(
        "/api/me/status",
        json={"stage": "I20_RECEIVED", "dso_rec_date": R.isoformat()},
        headers=auth,
    )
    banner = client.get("/api/me/checklist", headers=auth).json()["graduation_banner"]
    assert banner["window_closes_on"] == "2026-07-31"
    assert banner["window_opens_on"] == "2026-03-17"


def test_banner_keeps_p60_when_r30_is_later():
    later_r = date(2026, 8, 1)  # R+30 = 2026-08-31, after P+60
    assert graduation_banner(P, date(2026, 6, 1), later_r).window_closes_on == P60


def test_banner_closes_when_today_is_past_r30_but_before_p60():
    today = date(2026, 8, 1)  # after 2026-07-31, before 2026-08-14
    banner = graduation_banner(P, today, R)
    assert banner.kind == BannerKind.CLOSED
    assert banner.days_left is None


@pytest.mark.parametrize(
    "today",
    [date(2025, 1, 1), date(2026, 3, 16), date(2026, 6, 15), date(2026, 7, 1), date(2026, 8, 14), date(2026, 8, 15)],
)
def test_banner_without_r_matches_the_program_end_window(today):
    banner = graduation_banner(P, today)
    status = window_status(P, today)
    if status == WindowStatus.NOT_OPEN and (P - today).days > TOO_EARLY_DAYS:
        assert banner.kind == BannerKind.TOO_EARLY
    else:
        assert banner.kind == BannerKind(status.value)
    if status == WindowStatus.AFTER_PROGRAM_END:
        assert banner.days_left == (P60 - today).days


def demo_params_for(program_end: date):
    from app.mock.opt_demo import demo_profile

    profile = demo_profile()
    profile.program_end_date = program_end
    return demo_params(profile)


def _set_program_end(client, auth):
    resp = client.put(
        "/api/me/onboarding",
        json={"school_id": "uw", "program_end_date": P.isoformat(), "degree_level": "MASTER"},
        headers=auth,
    )
    assert resp.status_code == 200
