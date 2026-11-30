"""The only module that talks to the LLM API (Gemini, google-genai 3.6.1)."""

from typing import TypeVar

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from app import config

TIMEOUT_MS = 20_000  # HttpOptions.timeout is in milliseconds
T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(Exception):
    """No API key, or the LLM call failed. Callers fall back to non-AI behavior."""


_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if not config.GEMINI_API_KEY:
        raise LLMUnavailable("GEMINI_API_KEY is not set")
    if _client is None:
        _client = genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=TIMEOUT_MS))
    return _client


def generate_json(system: str, user: str, schema: type[T], *, model: str | None = None,
                  thinking: types.ThinkingLevel = types.ThinkingLevel.LOW, max_output_tokens: int = 2048) -> T:
    """One call that must return JSON matching `schema`. gemini-3.8-flash thinking: LOW, MEDIUM or HIGH."""
    try:
        response = _get_client().models.generate_content(
            model=model or config.FAST_MODEL,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,  # fixed text, identical across requests, so implicit caching can hit
                response_mime_type="application/json",
                response_json_schema=schema.model_json_schema(),
                thinking_config=types.ThinkingConfig(thinking_level=thinking),
                max_output_tokens=max_output_tokens,
            ),
        )
    except errors.APIError as e:  # 4xx / 5xx from the API
        raise LLMUnavailable(f"{e.code} {e.status}: {e.message}") from e
    except Exception as e:  # timeouts and network errors come from the HTTP client package
        raise LLMUnavailable(str(e)) from e
    try:
        return schema.model_validate_json(response.text or "")
    except ValidationError as e:
        raise LLMUnavailable("response did not match the schema") from e
