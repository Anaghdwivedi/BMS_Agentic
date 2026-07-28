from pydantic_settings import BaseSettings
from functools import lru_cache
import sys


class Settings(BaseSettings):
    # ── App ────────────────────────────────────────────────────────────────────
    APP_NAME:    str  = "Bid Management Automation System"
    APP_VERSION: str  = "2.0.0"
    DEBUG:       bool = False
    HOST:        str  = "0.0.0.0"
    PORT:        int  = 8000

    # ── LLM ────────────────────────────────────────────────────────────────────
    ANTHROPIC_API_KEY: str = ""
    OPENAI_API_KEY:    str = ""
    GROQ_API_KEY:      str = ""
    GROQ_MODEL:        str = "llama-3.1-8b-instant"
    FIREFLIES_API_KEY: str = ""
    DEFAULT_MEETING_URL: str = ""
    LLM_PROVIDER:      str = "claude"   # "claude" | "groq" | "openai"
    MAX_TOKENS:        int = 2000
    LLM_REQUEST_TIMEOUT: int  = 60    # seconds; applied to all SDK clients
    LLM_MAX_WORKERS:     int  = 3     # parallel threads for chunk processing
    LLM_CACHE_ENABLED:   bool = True  # in-memory LRU cache for duplicate prompts

    # ── Phase 1: PDF + Chunking ────────────────────────────────────────────────
    CHUNK_SIZE:    int = 15000
    CHUNK_OVERLAP: int = 2000

    # ── Database ───────────────────────────────────────────────────────────────
    DATABASE_URL: str = ""

    # ── Storage ────────────────────────────────────────────────────────────────
    STORAGE_BACKEND:       str  = "local"
    MINIO_ENDPOINT:        str  = ""
    MINIO_ACCESS_KEY:      str  = ""
    MINIO_SECRET_KEY:      str  = ""
    MINIO_BUCKET_NAME:     str  = "bid-automation"
    MINIO_SECURE:          bool = True
    AWS_ACCESS_KEY_ID:     str  = ""
    AWS_SECRET_ACCESS_KEY: str  = ""
    AWS_BUCKET_NAME:       str  = "bid-automation-bucket"
    AWS_REGION:            str  = "ap-south-1"

    # ── Email ──────────────────────────────────────────────────────────────────
    SENDGRID_API_KEY:   str = ""
    DEFAULT_FROM_EMAIL: str = ""
    DEFAULT_TO_EMAIL:   str = ""

    # ── API Security ───────────────────────────────────────────────────────────
    # Set BMS_API_KEY to require a Bearer token on all state-changing endpoints.
    # Leave empty for local dev (open access). Never leave empty in production.
    BMS_API_KEY:     str = ""
    # Comma-separated list of allowed CORS origins.
    ALLOWED_ORIGINS: str = "http://localhost:8000,http://localhost:3000"

    # ── JWT / Multi-user Auth ─────────────────────────────────────────────────
    # Change JWT_SECRET_KEY before deploying to production.
    JWT_SECRET_KEY:     str = "bms-change-me-use-32-random-chars-in-prod"
    JWT_EXPIRE_MINUTES: int = 480        # 8 hours
    # Default admin created on first startup when the users table is empty.
    DEFAULT_ADMIN_USER: str = "admin"
    DEFAULT_ADMIN_PASS: str = "admin1234"

    class Config:
        env_file = ".env"
        extra    = "ignore"


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


def validate_config() -> None:
    """Fail fast at startup if required configuration is missing."""
    errors = []

    provider = settings.LLM_PROVIDER.lower()
    if provider == "claude" and not settings.ANTHROPIC_API_KEY:
        errors.append("ANTHROPIC_API_KEY is required when LLM_PROVIDER=claude")
    elif provider == "groq" and not settings.GROQ_API_KEY:
        errors.append("GROQ_API_KEY is required when LLM_PROVIDER=groq")
    elif provider == "openai" and not settings.OPENAI_API_KEY:
        errors.append("OPENAI_API_KEY is required when LLM_PROVIDER=openai")
    elif provider not in ("claude", "groq", "openai"):
        errors.append(f"LLM_PROVIDER must be 'claude', 'groq', or 'openai' — got '{provider}'")

    if errors:
        print("\n" + "=" * 66)
        print("  CONFIGURATION ERROR — pipeline cannot start")
        print("=" * 66)
        for e in errors:
            print(f"  ✗ {e}")
        print("\n  Fix these in your .env file, then re-run.")
        print("=" * 66 + "\n")
        sys.exit(1)
