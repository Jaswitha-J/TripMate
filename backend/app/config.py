"""Centralized configuration for TripMate AI.

Reads settings from the existing project `.env` file without modifying it.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve repository root (.../TRIPMATE)
ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT_DIR / ".env"
DEFAULT_SQLITE_PATH = ROOT_DIR / "tripmate_local.db"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE) if ENV_FILE.exists() else None,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "TripMate AI"
    app_env: str = "development"
    debug: bool = False

    # LLM (Groq)
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    # Web Search (Tavily)
    tavily_api_key: str = ""

    # Flights (AviationStack)
    aviationstack_api_key: str = ""
    aviationstack_base_url: str = "http://api.aviationstack.com/v1"

    # Database
    database_url: str = f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"
    sqlite_fallback_url: str = f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"
    allow_sqlite_fallback: bool = True

    # CORS
    cors_origins: str = "*"

    @property
    def parsed_cors_origins(self) -> List[str]:
        raw = self.cors_origins.strip()
        if raw == "*":
            return ["*"]
        return [o.strip() for o in raw.split(",") if o.strip()]

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith(("postgresql", "postgres"))

    def psycopg_dsn(self) -> str:
        """Convert SQLAlchemy PostgreSQL URL to a libpq/psycopg DSN."""
        dsn = self.database_url
        for prefix in ("postgresql+psycopg://", "postgresql+psycopg2://", "postgres://"):
            if dsn.startswith(prefix):
                return "postgresql://" + dsn[len(prefix):]
        return dsn

    def integration_status(self) -> dict[str, object]:
        """Return non-secret configuration status flags for health checks."""
        return {
            "groq_configured": bool(self.groq_api_key.strip()),
            "groq_model": self.groq_model,
            "tavily_configured": bool(self.tavily_api_key.strip()),
            "aviationstack_configured": bool(self.aviationstack_api_key.strip()),
            "database_configured_scheme": self.database_url.split("://")[0]
            if "://" in self.database_url
            else "unknown",
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
