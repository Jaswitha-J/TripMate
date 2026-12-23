"""Health and integration status endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from backend.app.config import get_settings
from backend.app.db.database import get_db_status
from backend.app.services.llm import get_groq_model_status

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health_check() -> dict:
    """Return service health, database backend info, and non-secret integration flags."""
    settings = get_settings()
    integ = settings.integration_status()
    integ["groq_status"] = get_groq_model_status()
    return {
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.app_env,
        "database": get_db_status(),
        "integrations": integ,
    }
