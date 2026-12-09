"""PRD v1.3 gaps: archived OPT plans, analytics without sensitive values, post-filing INFO."""

import json

from app.store import get_store


def _events(client, headers):
    res = client.get("/api/me/events", headers=headers)
    assert res.status_code == 200
    return res.json()["events"]


def _names(events):
    return [e["name"] for e in events]


def test_change_opt_selection_archives_plan_and_hides_it(client, auth):
    client.patch("/api/me/tasks/T01", json={"status": "COMPLETED"}, headers=auth)
    before = client.get("/api/me/profile", headers=auth).json()["profile"]

    assert client.post("/api/me/opt-plan/archive", headers=auth).status_code == 204

    profile = client.get("/api/me/profile", headers=auth).json()["profile"]
    assert profile["program_end_date"] == before["program_end_date"]
    assert profile["degree_level"] == before["degree_level"]
    assert profile["opt_selection"] is None
    assert profile["stage"] is None
    assert profile["offer"] is None

    plan = client.get("/api/me/opt-plan", headers=auth).json()
    assert plan["status"] == "ACTIVE"
    assert next(t for t in plan["tasks"] if t["id"] == "T01")["status"] != "COMPLETED"

    entries = client.get("/api/me/history", headers=auth).json()["entries"]
    assert len(entries) == 1
    assert entries[0]["task_statuses"]["T01"] == "COMPLETED"
    assert entries[0]["profile"]["opt_selection"]["opt_type"] == "POST_COMPLETION"

    # Archiving again, with no OPT plan left, does not add another history row.
    assert client.post("/api/me/opt-plan/archive", headers=auth).status_code == 204
    assert len(client.get("/api/me/history", headers=auth).json()["entries"]) == 1


def test_onboarding_event_stores_a_bucket_not_the_date(client, auth):
    body = {"school_id": "uw", "program_end_date": "2028-06-15", "degree_level": "MASTER"}
    assert client.put("/api/me/onboarding", json=body, headers=auth).status_code == 200
    event = next(e for e in _events(client, auth) if e["name"] == "onboarding_completed")
    assert event["props"]["degree_level"] == "MASTER"
    assert event["props"]["months_to_graduation_bucket"] == "over_12"
    assert "2028-06-15" not in json.dumps(event)


def test_client_event_drops_message_text_and_dates(client, auth):
    body = {"name": "contact_panel_opened", "props": {
        "entry": "widget", "message": "Please email me at student@uw.edu about 2027-07-12",
        "offer_start_date": "2027-07-12",
    }}
    assert client.post("/api/me/events", json=body, headers=auth).status_code == 204
    event = next(e for e in _events(client, auth) if e["name"] == "contact_panel_opened")
    assert event["props"] == {"entry": "widget"}


def test_unknown_analytics_event_rejected(client, auth):
    res = client.post("/api/me/events", json={"name": "password_reset", "props": {}}, headers=auth)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "validation_error"


def test_assistant_event_omits_the_question(client, auth):
    secret = "When is my filing deadline, and my passport is X1234567?"
    res = client.post("/api/assistant/messages", json={"message": secret, "current_page": "timeline"}, headers=auth)
    assert res.status_code == 200
    event = next(e for e in _events(client, auth) if e["name"] == "ai_message_sent")
    assert event["props"]["page"] == "timeline"
    assert event["props"]["language"] in ("en", "zh")
    assert secret not in json.dumps(event)
    assert "X1234567" not in json.dumps(event)


def test_draft_event_omits_the_question(client, auth):
    question = "Can you check my SEVIS number N0012345678?"
    body = {"question_type": "CONFIRM_DATES", "user_question": question, "current_task_id": "T05"}
    assert client.post("/api/me/dso-drafts", json=body, headers=auth).status_code == 200
    event = next(e for e in _events(client, auth) if e["name"] == "draft_generated")
    assert event["props"] == {"question_type": "CONFIRM_DATES"}
    assert "N0012345678" not in json.dumps(event)


def test_feedback_event_stores_the_rating_not_the_comment(client, auth):
    body = {"rating": "DOWN", "comment": "The date 2027-04-19 is wrong", "intent": "DEADLINE"}
    assert client.post("/api/assistant/feedback", json=body, headers=auth).status_code == 201
    event = next(e for e in _events(client, auth) if e["name"] == "ai_feedback")
    assert event["props"] == {"intent": "DEADLINE", "value": "DOWN"}


def test_changing_offer_start_after_filing_reports_info_and_keeps_n5(client, auth):
    status = {"stage": "I765_FILED", "uscis_receipt_date": "2027-03-25", "requested_start_date": "2027-07-01"}
    assert client.put("/api/me/status", json=status, headers=auth).status_code == 200
    offer = {"has_offer": True, "offer_start_date": "2027-08-01", "start_flexible": "NOT_SURE",
             "premium_intent": "NO"}
    assert client.put("/api/me/offer", json=offer, headers=auth).status_code == 200
    plan = client.get("/api/me/opt-plan", headers=auth).json()
    n5 = next(n for n in plan["nodes"] if n["id"] == "N5")
    assert n5["date"] == "2027-07-01"
    assert "INFO" in plan["risk_labels"]
    changed = [e for e in _events(client, auth) if e["name"] == "timeline_inputs_changed"]
    assert changed[0]["props"] == {"field": "offer_start_date"}
    assert "2027-08-01" not in json.dumps(changed)


def test_account_deleted_event_is_anonymous(client, auth, store):
    assert client.delete("/api/me", headers=auth).status_code == 204
    anonymous = store.events(None)
    assert [e.name for e in anonymous] == ["account_deleted"]
    assert anonymous[0].props == {}
    assert anonymous[0].user_id is None
    assert get_store().events("missing") == []
