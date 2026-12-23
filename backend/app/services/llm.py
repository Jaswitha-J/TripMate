"""Groq LLM client factory for TripMate AI with automatic model fallback.

If the model specified in `.env` (`GROQ_MODEL`) is unavailable or deprecated on the
configured Groq account, this module automatically queries Groq's live model list
and selects the best available chat/instruction model without modifying `.env`.
"""

from __future__ import annotations

import logging
from typing import Optional

from groq import Groq
from langchain_groq import ChatGroq

from backend.app.config import get_settings

logger = logging.getLogger(__name__)

# Ordered preference list for fallback when configured GROQ_MODEL is unavailable.
PREFERRED_FALLBACK_MODELS: tuple[str, ...] = (
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
)

_NON_CHAT_KEYWORDS = (
    "whisper",
    "prompt-guard",
    "safeguard",
    "orpheus",
    "tts",
    "embed",
    "moderation",
    "guard",
)

_resolved_model: Optional[str] = None
_model_warning: Optional[str] = None


def is_groq_available() -> bool:
    return bool(get_settings().groq_api_key.strip())


def _is_chat_model(model_id: str) -> bool:
    low = model_id.lower()
    return not any(k in low for k in _NON_CHAT_KEYWORDS)


def resolve_groq_model(force_refresh: bool = False) -> str:
    """Resolve a working Groq model for the configured API key."""
    global _resolved_model, _model_warning
    settings = get_settings()
    configured = (settings.groq_model or "").strip() or "llama-3.3-70b-versatile"

    if _resolved_model and not force_refresh:
        return _resolved_model

    api_key = settings.groq_api_key.strip()
    if not api_key:
        _resolved_model = configured
        return configured

    try:
        client = Groq(api_key=api_key, timeout=8.0)
        available = [m.id for m in client.models.list().data if getattr(m, "id", None)]
        if configured in available:
            _resolved_model = configured
            _model_warning = None
            return configured

        chat_models = [m for m in available if _is_chat_model(m)]
        chosen: Optional[str] = None
        for pref in PREFERRED_FALLBACK_MODELS:
            if pref in chat_models:
                chosen = pref
                break
        if not chosen and chat_models:
            chosen = sorted(chat_models)[0]

        if chosen:
            _resolved_model = chosen
            _model_warning = (
                f"Configured GROQ_MODEL '{configured}' was not found on this Groq account. "
                f"Automatically using '{chosen}'."
            )
            logger.warning(_model_warning)
            return chosen
    except Exception as exc:
        logger.warning("Could not query Groq model list; using '%s' (%s)", configured, exc)

    _resolved_model = configured
    return configured


def get_groq_model_status() -> dict[str, Optional[str]]:
    configured = (get_settings().groq_model or "").strip() or "llama-3.3-70b-versatile"
    return {
        "configured_model": configured,
        "active_model": _resolved_model or configured,
        "warning": _model_warning,
    }


def reset_model_cache() -> None:
    """Reset cached model resolution (used by tests)."""
    global _resolved_model, _model_warning
    _resolved_model = None
    _model_warning = None


def get_llm(
    temperature: float = 0.3,
    max_tokens: Optional[int] = 2048,
    model_override: Optional[str] = None,
) -> ChatGroq:
    """Instantiate a ChatGroq client using existing `.env` credentials."""
    settings = get_settings()
    api_key = settings.groq_api_key.strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not configured in .env")

    model_name = model_override or resolve_groq_model()
    kwargs: dict[str, object] = {
        "api_key": api_key,
        "model": model_name,
        "temperature": temperature,
        "timeout": 45,
        "max_retries": 2,
    }
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    return ChatGroq(**kwargs)
