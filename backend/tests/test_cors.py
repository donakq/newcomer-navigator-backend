"""CORS defaults to the known frontends, not every origin."""

import os

import pytest

from app.config import DEFAULT_CORS_ORIGINS, cors_origins
from app.main import app


def test_default_allowlist_is_explicit(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    origins = cors_origins()
    assert origins == list(DEFAULT_CORS_ORIGINS)
    assert "*" not in origins
    assert "http://localhost:3000" in origins
    assert "http://127.0.0.1:3000" in origins
    assert "https://newcomer-navigator-web-preprod.vercel.app" in origins
    assert "https://newcomer-navigator-web.vercel.app" in origins


def test_blank_cors_env_keeps_the_default(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "  ,  ")
    assert cors_origins() == list(DEFAULT_CORS_ORIGINS)


def test_cors_env_replaces_the_default(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", " https://example.edu , http://localhost:3000 ")
    assert cors_origins() == ["https://example.edu", "http://localhost:3000"]


def _configured_origins() -> list[str]:
    for middleware in app.user_middleware:
        if middleware.cls.__name__ == "CORSMiddleware":
            return list(middleware.kwargs["allow_origins"])
    raise AssertionError("CORS middleware is not installed")


@pytest.mark.skipif(bool(os.getenv("CORS_ORIGINS", "").strip()), reason="CORS_ORIGINS overrides the default")
def test_app_uses_the_default_allowlist():
    assert _configured_origins() == list(DEFAULT_CORS_ORIGINS)


@pytest.mark.skipif(bool(os.getenv("CORS_ORIGINS", "").strip()), reason="CORS_ORIGINS overrides the default")
def test_known_frontend_is_allowed_and_other_origins_are_not(client):
    ok = client.get("/api/health", headers={"Origin": "https://newcomer-navigator-web.vercel.app"})
    assert ok.headers["access-control-allow-origin"] == "https://newcomer-navigator-web.vercel.app"
    blocked = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert blocked.headers.get("access-control-allow-origin") is None
