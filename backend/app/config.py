import os

LLM_API_KEY = os.getenv("LLM_API_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")

# Browser origins allowed to call the API. CORS_ORIGINS replaces this list when set.
# Do not default to "*": the API is on a public host and answers with student profiles.
DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "https://newcomer-navigator-web-preprod.vercel.app",
    "https://newcomer-navigator-web.vercel.app",
)


def cors_origins() -> list[str]:
    """Explicit allowlist. A blank or unset CORS_ORIGINS keeps the built-in list; a set value replaces it."""
    raw = os.getenv("CORS_ORIGINS")
    if raw is None or not raw.strip():
        return list(DEFAULT_CORS_ORIGINS)
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
    return origins or list(DEFAULT_CORS_ORIGINS)


CORS_ORIGINS = cors_origins()
APP_VERSION = "0.1.0"
DEFAULT_TIMEZONE = "America/Los_Angeles"  # UW; used until the student's timezone is known

# Fixed login code 000000. Off unless this is exactly a true value, so production cannot inherit it.
_MOCK_LOGIN_TRUE = {"1", "true", "yes", "on"}


def allow_mock_login() -> bool:
    """True only when AUTH_ALLOW_MOCK_CODE is set for local dev, tests, or pre-prod."""
    return os.getenv("AUTH_ALLOW_MOCK_CODE", "").strip().lower() in _MOCK_LOGIN_TRUE
FAST_MODEL = os.getenv("FAST_MODEL", "claude-haiku-5-5")
# Which LLM app.ai.client uses: "anthropic" (LLM_API_KEY + FAST_MODEL) or "gemini" (GEMINI_API_KEY + GEMINI_MODEL).
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "anthropic")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")  # free tier on the Gemini API (Nov 2026)
