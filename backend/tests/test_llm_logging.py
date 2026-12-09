"""One log line per model call (`llm_call`) and one per assistant step outcome (`llm_result`), so Vercel runtime
logs show that Gemini ran, how long it took, the tokens it used, and when code fell back. Never the student's text.
"""

import logging

import pytest
from google.genai import errors, types
from pydantic import BaseModel

from app import config
from app.ai import answerer, classifier, client
from app.ai.answerer import Answer
from app.ai.classifier import Classification
from app.ai.client import LLMUnavailable

QUESTION = "my secret question about OPT"


class Label(BaseModel):
    scope: str


@pytest.fixture
def lines():
    """Capture what the app.ai.llm logger writes (it does not propagate to the root logger)."""
    captured: list[str] = []

    class ListHandler(logging.Handler):
        def emit(self, record):
            captured.append(record.getMessage())

    handler = ListHandler()
    logger = logging.getLogger("app.ai.llm")
    logger.addHandler(handler)
    yield captured
    logger.removeHandler(handler)


class FakeGemini:
    def __init__(self, result):
        self.result = result
        self.models = self

    def generate_content(self, **kw):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _response(text: str, **usage) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=[types.Part(text=text)]))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(**usage))


@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(config, "GEMINI_MODEL", "gemini-3.8-flash")

    def install(result):
        monkeypatch.setattr(client, "_gemini_client", lambda: FakeGemini(result))
    return install


# --- llm_call: one line per model call ---


def test_successful_call_logs_provider_model_latency_and_tokens(gemini, lines):
    gemini(_response('{"scope": "IN"}', prompt_token_count=1650, cached_content_token_count=1200,
                     thoughts_token_count=200, candidates_token_count=90))
    client.parse("SYSTEM", QUESTION, Label, step="classify")
    [line] = lines
    for part in ("llm_call", "step=classify", "provider=gemini", "model=gemini-3.8-flash", "outcome=ok",
                 "prompt_tokens=1650", "cached_tokens=1200", "thought_tokens=200", "output_tokens=90", "ms="):
        assert part in line


def test_api_error_is_logged_without_its_message(gemini, lines):
    gemini(errors.APIError(429, {"error": {"code": 429, "message": "quota exceeded", "status": "RESOURCE_EXHAUSTED"}}))
    with pytest.raises(LLMUnavailable):
        client.parse("SYSTEM", QUESTION, Label, step="answer")
    [line] = lines
    assert "outcome=error" in line and "error=APIError" in line and "code=429" in line
    assert "quota" not in line


def test_unparseable_reply_is_logged(gemini, lines):
    gemini(_response("not json", prompt_token_count=10, candidates_token_count=2))
    with pytest.raises(LLMUnavailable):
        client.parse("SYSTEM", QUESTION, Label, step="classify")
    assert "outcome=error" in lines[0] and "error=unparseable" in lines[0]


def test_missing_key_is_logged(gemini, lines, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    with pytest.raises(LLMUnavailable):
        client.parse("SYSTEM", QUESTION, Label, step="classify")
    assert "outcome=unavailable" in lines[0] and "reason=no_key" in lines[0]


def test_student_text_is_never_logged(gemini, lines):
    gemini(_response('{"scope": "IN"}', prompt_token_count=5, candidates_token_count=1))
    client.parse("SYSTEM PROMPT TEXT", QUESTION, Label, step="classify")
    assert all(QUESTION not in line and "SYSTEM PROMPT TEXT" not in line for line in lines)


def test_classifier_and_answerer_name_their_step(monkeypatch):
    steps = []
    monkeypatch.setattr(client, "parse", lambda *a, step="llm", **kw: steps.append(step) or (_ for _ in ()).throw(
        LLMUnavailable("stop")))
    with pytest.raises(LLMUnavailable):
        classifier.classify("hi")
    assert steps == ["classify"]


# --- llm_result: what the assistant did with the model's output ---


URL = "/api/assistant/messages"


def _label(**kw) -> Classification:
    base = dict(intent="NEXT_STEP", scope="IN", risk="NONE", topic=None, confidence=0.9, missing_slots=[])
    return Classification(**{**base, **kw})


def _answer(**kw) -> Answer:
    base = dict(answer="Request your OPT I-20 from UW ISS first.", source_ids=["uw-post-completion-opt"],
                dates_mentioned=[], needs_school_confirmation=False, suggested_action="NONE", task_id=None)
    return Answer(**{**base, **kw})


def _ask(client_, auth):
    return client_.post(URL, json={"message": QUESTION, "current_page": "checklist"}, headers=auth).json()


def test_classifier_fallback_is_logged(client, auth, lines, monkeypatch):
    monkeypatch.setattr(classifier, "classify", lambda m: (_ for _ in ()).throw(LLMUnavailable("down")))
    monkeypatch.setattr(answerer, "write", lambda *a: (_ for _ in ()).throw(LLMUnavailable("down")))
    _ask(client, auth)
    assert any("llm_result" in l and "step=classify" in l and "outcome=fallback" in l and "reason=unavailable" in l
               for l in lines)


@pytest.mark.parametrize("answer,reason", [
    (_answer(), None),
    (_answer(source_ids=["made-up"]), "invalid_source"),
    (_answer(source_ids=[]), "no_source"),
    (_answer(answer="File by 2027-03-01.", dates_mentioned=["2027-03-01"]), "invalid_date"),
])
def test_answer_outcome_is_logged(client, auth, lines, monkeypatch, answer, reason):
    monkeypatch.setattr(classifier, "classify", lambda m: _label())
    monkeypatch.setattr(answerer, "write", lambda *a: answer)
    _ask(client, auth)
    [line] = [l for l in lines if "llm_result" in l and "step=answer" in l]
    assert ("outcome=ok" in line) if reason is None else (f"outcome=fallback" in line and f"reason={reason}" in line)
    assert QUESTION not in line


def test_answer_step_unavailable_is_logged(client, auth, lines, monkeypatch):
    monkeypatch.setattr(classifier, "classify", lambda m: _label())
    monkeypatch.setattr(answerer, "write", lambda *a: (_ for _ in ()).throw(LLMUnavailable("down")))
    _ask(client, auth)
    assert any("step=answer" in l and "outcome=fallback" in l and "reason=unavailable" in l for l in lines)
