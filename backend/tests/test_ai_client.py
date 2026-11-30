"""Gemini client: one structured-JSON call; every failure becomes LLMUnavailable. No real API calls."""

import pytest
from google.genai import errors, types
from pydantic import BaseModel

from app.ai import client as llm


class Label(BaseModel):
    scope: str
    confidence: float


def _response(text: str) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=[types.Part(text=text)]))])


@pytest.fixture
def fake_api(monkeypatch):
    """A real genai.Client whose generate_content is replaced; returns the kwargs of the last call."""
    monkeypatch.setattr(llm.config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(llm, "_client", None)
    calls: dict = {}

    def install(result):
        def fake(**kwargs):
            calls.update(kwargs)
            if isinstance(result, Exception):
                raise result
            return result
        monkeypatch.setattr(llm._get_client().models, "generate_content", fake)
        return calls
    return install


def test_without_key_raises(monkeypatch):
    monkeypatch.setattr(llm.config, "GEMINI_API_KEY", "")
    with pytest.raises(llm.LLMUnavailable):
        llm.generate_json("s", "u", Label)


def test_returns_parsed_model_and_sends_schema(fake_api):
    calls = fake_api(_response('{"scope": "IN", "confidence": 0.9}'))
    out = llm.generate_json("system text", "What is OPT?", Label, thinking=types.ThinkingLevel.MEDIUM)
    assert out == Label(scope="IN", confidence=0.9)
    cfg = calls["config"]
    assert calls["contents"] == "What is OPT?"
    assert cfg.system_instruction == "system text"
    assert cfg.response_mime_type == "application/json"
    assert set(cfg.response_json_schema["properties"]) == {"scope", "confidence"}
    assert cfg.thinking_config.thinking_level == types.ThinkingLevel.MEDIUM


def test_timeout_is_twenty_seconds_in_milliseconds(fake_api):
    fake_api(_response("{}"))
    assert llm._get_client()._api_client._http_options.timeout == 20_000


def test_bad_json_raises(fake_api):
    fake_api(_response("not json"))
    with pytest.raises(llm.LLMUnavailable):
        llm.generate_json("s", "u", Label)


def test_api_error_raises(fake_api):
    fake_api(errors.ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE", "message": "overloaded"}}))
    with pytest.raises(llm.LLMUnavailable, match="503"):
        llm.generate_json("s", "u", Label)


def test_network_error_raises(fake_api):
    fake_api(TimeoutError("timed out"))
    with pytest.raises(llm.LLMUnavailable):
        llm.generate_json("s", "u", Label)
