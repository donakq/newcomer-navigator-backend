"""Assistant step 2: in-scope questions from signed-in students are answered from the reviewed catalog and the
student's date-engine plan, then checked in code (design: OPT MVP AI Assistant Design, section 5).

Both model calls are faked; no test calls a real API. The `auth` student: P 2027-06-11, offer start 2027-07-12.
"""

import pytest

from app.ai import answerer, classifier
from app.ai.answerer import Answer
from app.ai.classifier import Classification
from app.ai.client import LLMUnavailable

URL = "/api/assistant/messages"


def _label(**kw) -> Classification:
    base = dict(intent="NEXT_STEP", scope="IN", risk="NONE", topic=None, confidence=0.9, missing_slots=[])
    return Classification(**{**base, **kw})


def _answer(**kw) -> Answer:
    base = dict(answer="Request your OPT I-20 from UW ISS first.", source_ids=["uw-post-completion-opt"],
                dates_mentioned=[], needs_school_confirmation=False, suggested_action="NONE", task_id=None)
    return Answer(**{**base, **kw})


@pytest.fixture
def fake(monkeypatch):
    """Fake both steps: set `.label` and `.answer` (or `.answer_error`); `.answer_calls` records (system, user)."""

    class Fake:
        label = _label()
        answer = _answer()
        answer_error: Exception | None = None
        answer_calls: list[tuple[str, str]] = []

    def fake_parse(system, user, output_format, **kw):
        assert output_format is Answer, "only the answer step goes through client.parse here"
        Fake.answer_calls.append((system, user))
        if Fake.answer_error:
            raise Fake.answer_error
        return Fake.answer

    Fake.answer_calls = []
    monkeypatch.setattr(classifier, "classify", lambda message: Fake.label)
    monkeypatch.setattr(answerer.client, "parse", fake_parse)
    return Fake


def _ask(client, auth, message="What should I do next?"):
    return client.post(URL, json={"message": message, "current_page": "checklist"}, headers=auth).json()


# --- The answer reaches the student only after code checks ---


def test_in_scope_question_gets_the_model_answer(client, auth, fake):
    data = _ask(client, auth)
    assert data["answer"] == "Request your OPT I-20 from UW ISS first."
    assert [s["id"] for s in data["sources"]] == ["uw-post-completion-opt"]
    assert data["scope"] == "IN"


def test_unknown_source_falls_back(client, auth, fake):
    fake.answer = _answer(source_ids=["made-up-source"])
    assert "can't verify" in _ask(client, auth)["answer"]


def test_answer_without_a_source_falls_back(client, auth, fake):
    fake.answer = _answer(source_ids=[])
    assert "can't verify" in _ask(client, auth)["answer"]


def test_date_not_in_the_plan_falls_back(client, auth, fake):
    fake.answer = _answer(answer="File by March 1, 2027.", dates_mentioned=["2027-03-01"])
    assert "can't verify" in _ask(client, auth, "When is my deadline?")["answer"]


@pytest.mark.parametrize("text", ["File by 2027-03-01.", "File by Mar 1, 2027.", "请在 2027年3月1日 前递交。"])
def test_date_written_only_in_the_text_is_also_checked(client, auth, fake, text):
    fake.answer = _answer(answer=text, dates_mentioned=[])
    assert "can't verify" in _ask(client, auth, "When is my deadline?")["answer"]


def test_date_from_the_plan_is_allowed(client, auth, fake):
    plan = client.get("/api/me/opt-plan", headers=auth).json()
    start = next(r["start"] for r in plan["ranges"] if r["id"] == "FILING_WINDOW")
    fake.answer = _answer(answer=f"You can file from {start}.", dates_mentioned=[start])
    assert _ask(client, auth, "When can I file?")["answer"] == f"You can file from {start}."


def test_suggested_task_becomes_an_open_task_action(client, auth, fake):
    fake.answer = _answer(suggested_action="OPEN_TASK", task_id="T02")
    action = next(a for a in _ask(client, auth)["actions"] if a["kind"] == "OPEN_TASK")
    assert action["target"] == "T02"
    assert action["label"] == "Request your OPT I-20 from UW ISS"


def test_unknown_task_is_dropped(client, auth, fake):
    fake.answer = _answer(suggested_action="OPEN_TASK", task_id="T99")
    assert all(a["kind"] != "OPEN_TASK" for a in _ask(client, auth)["actions"])


def test_school_confirmation_adds_contact_action(client, auth, fake):
    fake.answer = _answer(needs_school_confirmation=True)
    assert any(a["kind"] == "OPEN_CONTACT_PANEL" for a in _ask(client, auth)["actions"])


# --- When step 2 runs, and what it is sent ---


def test_answer_step_failure_keeps_the_step_1_reply(client, auth, fake):
    fake.answer_error = LLMUnavailable("no key")
    data = _ask(client, auth)
    assert "request your OPT I-20" in data["answer"]  # the step 1 placeholder, unchanged
    assert len(fake.answer_calls) == 1


def test_templates_routes_never_reach_step_2(client, auth, fake):
    fake.label = _label(scope="OUT", intent=None, topic="H-1B")
    assert "only help with OPT" in _ask(client, auth, "H-1B?")["answer"]
    assert fake.answer_calls == []


def test_signed_out_visitors_do_not_reach_step_2(client, fake):
    res = client.post(URL, json={"message": "What should I do next?", "current_page": "landing"})
    assert res.status_code == 200
    assert fake.answer_calls == []


def test_model_gets_the_redacted_question_and_the_students_plan(client, auth, fake):
    _ask(client, auth, "My SEVIS ID is N0012345678. What should I do next?")
    system, user = fake.answer_calls[0]
    assert "N0012345678" not in user
    assert "2027-06-11" in user  # program end date from the student's profile / plan
    assert "FILING_WINDOW" in user  # date-engine ranges are included
    assert "uw-post-completion-opt" in system  # reviewed sources are in the fixed prompt


def test_fixed_prompt_is_identical_and_large_enough_to_cache(client, auth, fake):
    """Same bytes on every request; Gemini Flash caches prompts of 4,096+ tokens (~4 chars per token)."""
    _ask(client, auth, "What should I do next?")
    _ask(client, auth, "What documents do I need?")
    systems = {system for system, _ in fake.answer_calls}
    assert len(systems) == 1
    assert len(systems.pop()) > 4 * 4096


def test_reply_language_is_passed_to_the_model(client, auth, fake):
    _ask(client, auth, "我下一步该做什么？")
    assert '"reply_language": "Chinese"' in fake.answer_calls[0][1]
