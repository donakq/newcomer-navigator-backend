"""The only module that talks to the LLM API.

Every parse() call writes one `llm_call` line to stdout (Vercel runtime logs): step, provider, model, outcome,
latency and token counts. Prompt and student text are never logged.
"""

import logging
import sys
import time
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from app import config

T = TypeVar("T", bound=BaseModel)

log = logging.getLogger("app.ai.llm")
if not log.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_handler)
log.setLevel(logging.INFO)
log.propagate = False  # one line per event, even if the server also configures the root logger


class LLMUnavailable(Exception):
    """No API key, or the LLM call failed. Callers fall back to non-AI behavior."""


def log_event(event: str, **fields) -> None:
    """`event key=value ...`; None values are left out. Callers must never pass student or prompt text."""
    log.info(" ".join([event, *(f"{k}={v}" for k, v in fields.items() if v is not None)]))


def _client() -> anthropic.Anthropic:
    if not config.LLM_API_KEY:
        raise LLMUnavailable("LLM_API_KEY is not set")
    return anthropic.Anthropic(api_key=config.LLM_API_KEY, timeout=20.0, max_retries=1)


def parse(system: str, user: str, output_format: type[T], model: str | None = None, max_tokens: int = 4096,
          step: str = "llm") -> T:
    """Structured output: the reply is validated against the Pydantic model `output_format`.

    Uses config.LLM_PROVIDER. Raises LLMUnavailable on a missing key, an unknown provider, an API or network
    error, a refusal or an unparseable reply, so callers have one failure to fall back from.
    `step` names the caller (classify, answer) in the log line.
    """
    info: dict = {"step": step, "provider": config.LLM_PROVIDER}
    start = time.perf_counter()
    try:
        if config.LLM_PROVIDER == "gemini":
            result = _parse_gemini(system, user, output_format, model, info)
        elif config.LLM_PROVIDER == "anthropic":
            result = _parse_anthropic(system, user, output_format, model, max_tokens, info)
        else:
            info.update(outcome="unavailable", reason="unknown_provider")
            raise LLMUnavailable(f"unknown LLM_PROVIDER {config.LLM_PROVIDER!r}")
        info["outcome"] = "ok"
        return result
    finally:
        info.setdefault("outcome", "error")
        info["ms"] = round((time.perf_counter() - start) * 1000)
        log_event("llm_call", **info)


def _parse_anthropic(system: str, user: str, output_format: type[T], model: str | None, max_tokens: int,
                     info: dict) -> T:
    info["model"] = model or config.FAST_MODEL
    if not config.LLM_API_KEY:
        info.update(outcome="unavailable", reason="no_key")
    client = _client()
    try:
        response = client.messages.parse(
            model=info["model"],
            max_tokens=max_tokens,
            # The system prompt is a fixed prefix: cache it (prefixes under the model's minimum just don't cache).
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_format=output_format,
        )
    except anthropic.APIStatusError as e:
        info.update(error=type(e).__name__, code=e.status_code)
        raise LLMUnavailable(str(e)) from e
    except (anthropic.APIError, ValueError) as e:
        info["error"] = type(e).__name__
        raise LLMUnavailable(str(e)) from e
    usage = response.usage
    info.update(prompt_tokens=usage.input_tokens, cached_tokens=usage.cache_read_input_tokens,
                output_tokens=usage.output_tokens)
    if response.stop_reason != "end_turn" or response.parsed_output is None:
        info["error"] = f"stop_{response.stop_reason}"
        raise LLMUnavailable(f"no usable output (stop_reason={response.stop_reason})")
    return response.parsed_output


def _gemini_client():
    """google-genai 3.x client; imported here so an Anthropic-only deployment never loads it."""
    from google import genai
    from google.genai import types

    return genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=20_000))  # ms


def _parse_gemini(system: str, user: str, output_format: type[T], model: str | None, info: dict) -> T:
    from google.genai import errors, types
    from pydantic import ValidationError

    info["model"] = model or config.GEMINI_MODEL
    if not config.GEMINI_API_KEY:
        info.update(outcome="unavailable", reason="no_key")
        raise LLMUnavailable("GEMINI_API_KEY is not set")
    client = _gemini_client()
    try:
        response = client.models.generate_content(
            model=info["model"],
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_json_schema=output_format.model_json_schema(),
            ),
        )
    except errors.APIError as e:  # quota (429), bad key, server errors
        info.update(error="APIError", code=e.code)
        raise LLMUnavailable(str(e)) from e
    except Exception as e:  # timeouts and network errors come from the HTTP client package
        info["error"] = type(e).__name__
        raise LLMUnavailable(str(e)) from e
    usage = getattr(response, "usage_metadata", None)  # logging must never break a working call
    if usage is not None:
        info.update(prompt_tokens=usage.prompt_token_count, cached_tokens=usage.cached_content_token_count or 0,
                    thought_tokens=usage.thoughts_token_count or 0, output_tokens=usage.candidates_token_count)
    try:
        return output_format.model_validate_json(response.text or "")
    except ValidationError as e:
        info["error"] = "unparseable"
        raise LLMUnavailable(f"unparseable Gemini output: {e}") from e


def complete(system: str, user: str, model: str | None = None, max_tokens: int = 512) -> str:
    client = _client()
    try:
        response = client.messages.create(
            model=model or config.FAST_MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
    except anthropic.APIError as e:
        raise LLMUnavailable(str(e)) from e
    text = "".join(block.text for block in response.content if block.type == "text")
    if not text:
        raise LLMUnavailable("empty response")
    return text
