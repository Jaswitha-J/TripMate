"""Shared LangGraph state definition for TripMate AI multi-agent workflow."""

from __future__ import annotations

from typing import Annotated, Any, Optional, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class TripMateState(TypedDict, total=False):
    """State passed across Supervisor, Flight, Research, Itinerary, Budget, and Responder nodes."""

    messages: Annotated[list[BaseMessage], add_messages]
    thread_id: str
    trip_id: Optional[str]
    user_query: str

    # Persistent/merged trip planning parameters
    trip_context: dict[str, Any]
    intent: str

    # Live tool outputs
    flight_results: list[dict[str, Any]]
    flight_note: str
    destination_research: list[dict[str, Any]]
    hotel_research: list[dict[str, Any]]
    weather_tips_research: list[dict[str, Any]]

    # Structured artifacts returned to the Trip Canvas UI
    existing_itinerary: Optional[dict[str, Any]]
    structured_itinerary: Optional[dict[str, Any]]
    recommended_hotels: list[dict[str, Any]]
    travel_tips: list[str]
    budget_breakdown: Optional[dict[str, Any]]
    sources: list[dict[str, Any]]

    # Execution trace for UI observability
    agent_trace: list[dict[str, Any]]
    final_response: str
