import os

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")  # paid tier only: free-tier content is used to improve Google products
DATABASE_URL = os.getenv("DATABASE_URL", "")
CORS_ORIGINS = [o for o in os.getenv("CORS_ORIGINS", "*").split(",") if o]
APP_VERSION = "0.1.0"
DEFAULT_TIMEZONE = "America/Los_Angeles"  # UW; used until the student's timezone is known
FAST_MODEL = os.getenv("FAST_MODEL", "gemini-3.8-flash")
