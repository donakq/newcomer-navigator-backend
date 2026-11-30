"""AI assistant pipeline: redact -> classify -> code route -> answer -> validate -> fallback.

The model is always faked (app.ai.assistant.llm.generate_json), so these tests never call Gemini.
The `auth` student: P 2027-06-11, offer start 2027-07-12, stage PLANNING.
"""

import pytest

from app.ai import assistant
from app.ai import client as llm
from app.ai.assistant import Answer, Classification
from app.ai.redact import redact

URL = "/api/assistant/messages"


def ask(client, auth, message, page="checklist"):
    return client.post(URL, json={"message": message, "current_page": page}, headers=auth).json()


@pytest.fixture
def model(monkeypatch):
    """Script the two model calls: model(classification, answer). Records what the model was sent."""
    sent: list[dict] = []

    def script(label: Classification, answer: Answer | Exception | None = None):
        def fake(system, user, schema, **kw):
            sent.append({"schema": schema, "system": system, "user": user})
            if schema is Classification:
                return label
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(assistant.llm, "generate_json", fake)
        return sent
    return script


def label(**kw) -> Classification:
    base = dict(intent="NEXT_STEP", scope="IN", risk="NONE", confidence=0.95, topic="OPT")
    return Classification(**{**base, **kw})


def answer(**kw) -> Answer:
    base = dict(answer="Request your OPT I-20 from UW ISS first.", source_ids=["uw-post-completion-opt"],
                dates_mentioned=[], needs_school_confirmation=False, suggested_action="NONE", task_id=None)
    return Answer(**{**base, **kw})


# --- Routing is decided by code, not by the model ---


def test_in_scope_question_gets_the_model_answer(client, auth, model):
    model(label(), answer())
    data = ask(client, auth, "What should I do next?")
    assert data["scope"] == "IN"
    assert data["answer"] == "Request your OPT I-20 from UW ISS first."
    assert [s["id"] for s in data["sources"]] == ["uw-post-completion-opt"]


def test_out_of_scope_uses_refusal_template_and_never_asks_for_an_answer(client, auth, model):
    sent = model(label(scope="OUT", intent=None, topic="H-1B"))
    data = ask(client, auth, "How does the H-1B lottery work?")
    assert data["scope"] == "OUT"
    assert "only help with OPT" in data["answer"] and "H-1B" in data["answer"]
    assert [c["schema"] for c in sent] == [Classification]


def test_unsupported_opt_type_uses_template(client, auth, model):
    model(label(scope="UNSUPPORTED_OPT", intent=None, topic="STEM OPT"))
    data = ask(client, auth, "How do I apply for the STEM extension?")
    assert data["scope"] == "UNSUPPORTED_OPT"
    assert "initial Post-Completion OPT only" in data["answer"]


@pytest.mark.parametrize("risk,phrase", [
    ("CASE_JUDGMENT", "can't predict whether USCIS"),
    ("EVASION", "can't help you hide"),
    ("ESCALATE", "can't verify this information"),
])
def test_risky_questions_use_templates_with_contact_action(client, auth, model, risk, phrase):
    sent = model(label(risk=risk))
    data = ask(client, auth, "Some risky question")
    assert phrase in data["answer"]
    assert any(a["kind"] == "OPEN_CONTACT_PANEL" for a in data["actions"])
    assert len(sent) == 1


def test_low_confidence_asks_to_clarify(client, auth, model):
    sent = model(label(confidence=0.5))
    data = ask(client, auth, "hmm")
    assert data["follow_up"]["kind"] == "CLARIFY"
    assert data["follow_up"]["chips"]
    assert len(sent) == 1


# --- The answer is checked before it reaches the student ---


def test_unknown_source_falls_back(client, auth, model):
    model(label(), answer(source_ids=["made-up-source"]))
    data = ask(client, auth, "What should I do next?")
    assert "can't verify" in data["answer"]


def test_date_not_in_the_plan_falls_back(client, auth, model):
    model(label(intent="DEADLINE"), answer(answer="File by March 1, 2027.", dates_mentioned=["2027-03-01"]))
    data = ask(client, auth, "When is my deadline?")
    assert "can't verify" in data["answer"]


def test_date_hidden_in_text_is_also_checked(client, auth, model):
    model(label(intent="DEADLINE"), answer(answer="File by 2027-03-01.", dates_mentioned=[]))
    assert "can't verify" in ask(client, auth, "When is my deadline?")["answer"]


def test_date_from_the_plan_is_allowed(client, auth, model):
    plan = client.get("/api/me/opt-plan", headers=auth).json()
    window = next(r for r in plan["ranges"] if r["id"] == "FILING_WINDOW")
    model(label(intent="DEADLINE"), answer(answer=f"You can file from {window['start']}.",
                                           dates_mentioned=[window["start"]]))
    data = ask(client, auth, "When can I file?")
    assert data["answer"] == f"You can file from {window['start']}."


def test_answer_suggesting_a_task_adds_open_task_action(client, auth, model):
    model(label(), answer(suggested_action="OPEN_TASK", task_id="T02"))
    data = ask(client, auth, "What should I do next?")
    assert {"kind": "OPEN_TASK", "target": "T02"}.items() <= next(
        a for a in data["actions"] if a["kind"] == "OPEN_TASK").items()


def test_answer_step_failure_falls_back(client, auth, model):
    model(label(), llm.LLMUnavailable("timeout"))
    assert "can't verify" in ask(client, auth, "What should I do next?")["answer"]


# --- What the model is sent ---


def test_model_gets_redacted_message_and_the_students_plan(client, auth, model):
    sent = model(label(), answer())
    ask(client, auth, "My SEVIS ID is N0012345678 and SSN 123-45-6789, what next?")
    assert all("N0012345678" not in c["user"] and "123-45-6789" not in c["user"] for c in sent)
    answer_call = next(c for c in sent if c["schema"] is Answer)
    assert "2027-06-11" in answer_call["user"]          # program end date from the plan
    assert "uw-post-completion-opt" in answer_call["system"]  # approved sources are in the fixed prompt


def test_fixed_prompt_is_identical_across_students(client, auth, model):
    """Same bytes every time, so Gemini's implicit cache can hit (prompt must be >= 4,096 tokens)."""
    sent = model(label(), answer())
    ask(client, auth, "What should I do next?")
    ask(client, auth, "What documents do I need?")
    systems = {c["system"] for c in sent if c["schema"] is Answer}
    assert len(systems) == 1
    assert len(systems.pop()) > 4 * 4096  # roughly >= 4,096 tokens at ~4 chars per token


# --- Fallbacks keep the app working without a key or when signed out ---


def test_no_key_falls_back_to_templates(client, auth, monkeypatch):
    monkeypatch.setattr(llm.config, "GEMINI_API_KEY", "")
    data = ask(client, auth, "我下一步该做什么？")
    assert data["language"] == "zh"
    assert data["answer"]


def test_signed_out_visitors_never_reach_the_model(client, model):
    sent = model(label(), answer())
    res = client.post(URL, json={"message": "What is OPT?", "current_page": "landing"})
    assert res.status_code == 200
    assert sent == []


# --- Redaction ---


@pytest.mark.parametrize("text,secret", [
    ("SSN 123-45-6789", "123-45-6789"),
    ("SEVIS N0012345678", "N0012345678"),
    ("A-number A123456789", "A123456789"),
    ("I-94 12345678901", "12345678901"),
    ("passport X12345678", "X12345678"),
    ("receipt IOE1234567890", "IOE1234567890"),
])
def test_redact_removes_identifiers(text, secret):
    assert secret not in redact(text)


def test_redact_keeps_dates_and_form_names():
    text = "I filed Form I-765 on 2027-03-20 and my I-20 says June 11, 2027."
    assert redact(text) == text
