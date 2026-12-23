"""Tavily real-time web research service for TripMate AI."""

from __future__ import annotations

import logging
from typing import Any

from backend.app.config import get_settings

logger = logging.getLogger(__name__)


def _normalize_results(raw: Any) -> list[dict[str, str]]:
    """Normalize TavilySearch output across library versions into clean dicts."""
    items: list[Any] = []
    if isinstance(raw, dict):
        items = raw.get("results") or []
    elif isinstance(raw, list):
        items = raw

    normalized: list[dict[str, str]] = []
    for entry in items:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        title = str(entry.get("title") or url or "Source").strip()
        content = str(entry.get("content") or entry.get("snippet") or "").strip()
        if title or content:
            normalized.append(
                {
                    "title": title[:180],
                    "url": url,
                    "content": content[:550],
                    "source": "tavily",
                }
            )
    return normalized


class TavilyService:
    """Wrapper around `langchain_tavily.TavilySearch` with graceful degradation."""

    def __init__(self, api_key: str | None = None) -> None:
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else settings.tavily_api_key).strip()

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def search(self, query: str, max_results: int = 5) -> dict[str, Any]:
        if not self.configured:
            return {
                "query": query,
                "results": [],
                "source": "unavailable",
                "error": "TAVILY_API_KEY is not configured.",
            }
        try:
            from langchain_tavily import TavilySearch

            tool = TavilySearch(
                max_results=max_results,
                topic="general",
                tavily_api_key=self.api_key,
            )
            raw = tool.invoke({"query": query})
            results = _normalize_results(raw)
            return {
                "query": query,
                "results": results,
                "source": "tavily",
                "error": None,
            }
        except Exception as exc:
            logger.warning("Tavily search failed for '%s': %s", query, exc)
            return {
                "query": query,
                "results": [],
                "source": "unavailable",
                "error": str(exc)[:220],
            }

    def search_destination(self, destination: str, interests: list[str] | None = None) -> dict[str, Any]:
        focus = f" {' '.join(interests[:3])}" if interests else " top attractions food neighborhoods"
        return self.search(f"{destination} travel guide{focus} best things to do", max_results=5)

    def search_hotels(self, destination: str, budget_level: str = "moderate") -> dict[str, Any]:
        tier = {
            "budget": "best affordable budget hotels hostels",
            "moderate": "best boutique mid-range hotels",
            "luxury": "best luxury resorts 5 star hotels",
        }.get((budget_level or "moderate").lower(), "best hotels")
        return self.search(f"{tier} in {destination} where to stay", max_results=4)

    def search_weather_tips(self, destination: str, start_date: str | None = None) -> dict[str, Any]:
        when = f" {start_date[:7]}" if start_date else ""
        return self.search(
            f"{destination} travel tips weather best time to visit local transport{when}",
            max_results=3,
        )


def get_tavily_service() -> TavilyService:
    return TavilyService()
