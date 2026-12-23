"""Compiled LangGraph workflow for TripMate AI with live streaming support."""

from __future__ import annotations

import logging
from typing import Any, Generator, Optional

from langchain_core.messages import HumanMessage
from langgraph.graph import END, START, StateGraph

from backend.app.agents.nodes import (
    budget_agent_node,
    flight_agent_node,
    itinerary_agent_node,
    research_agent_node,
    responder_node,
    supervisor_node,
)
from backend.app.agents.state import TripMateState
from backend.app.db.database import get_checkpointer

logger = logging.getLogger(__name__)


def _route_after_supervisor(state: TripMateState) -> str:
    intent = state.get("intent") or "chat"
    return {
        "plan_trip": "flight_agent",
        "flights": "flight_agent",
        "hotels": "research_agent",
        "refine_itinerary": "itinerary_agent",
        "budget": "budget_agent",
        "local_tips": "research_agent",
        "chat": "responder",
    }.get(intent, "responder")


def _route_after_flight(state: TripMateState) -> str:
    if (state.get("intent") or "") == "plan_trip":
        return "research_agent"
    return "responder"


def _route_after_research(state: TripMateState) -> str:
    intent = state.get("intent") or "chat"
    if intent == "plan_trip":
        return "itinerary_agent"
    if intent == "hotels":
        return "budget_agent"
    return "responder"


def _route_after_itinerary(state: TripMateState) -> str:
    return "budget_agent"


def build_graph(checkpointer: Any = None):
    """Build and compile the TripMate AI multi-agent StateGraph."""
    workflow = StateGraph(TripMateState)

    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("flight_agent", flight_agent_node)
    workflow.add_node("research_agent", research_agent_node)
    workflow.add_node("itinerary_agent", itinerary_agent_node)
    workflow.add_node("budget_agent", budget_agent_node)
    workflow.add_node("responder", responder_node)

    workflow.add_edge(START, "supervisor")
    workflow.add_conditional_edges(
        "supervisor",
        _route_after_supervisor,
        {
            "flight_agent": "flight_agent",
            "research_agent": "research_agent",
            "itinerary_agent": "itinerary_agent",
            "budget_agent": "budget_agent",
            "responder": "responder",
        },
    )
    workflow.add_conditional_edges(
        "flight_agent",
        _route_after_flight,
        {"research_agent": "research_agent", "responder": "responder"},
    )
    workflow.add_conditional_edges(
        "research_agent",
        _route_after_research,
        {
            "itinerary_agent": "itinerary_agent",
            "budget_agent": "budget_agent",
            "responder": "responder",
        },
    )
    workflow.add_conditional_edges(
        "itinerary_agent",
        _route_after_itinerary,
        {"budget_agent": "budget_agent"},
    )
    workflow.add_edge("budget_agent", "responder")
    workflow.add_edge("responder", END)

    return workflow.compile(checkpointer=checkpointer)


def _get_compiled_graph():
    return build_graph(checkpointer=get_checkpointer())


def _initial_state(
    message: str,
    thread_id: str,
    trip_id: Optional[str] = None,
    trip_context: Optional[dict[str, Any]] = None,
    existing_itinerary: Optional[dict[str, Any]] = None,
    forced_intent: Optional[str] = None,
) -> TripMateState:
    state: TripMateState = {
        "messages": [HumanMessage(content=message)],
        "thread_id": thread_id,
        "trip_id": trip_id,
        "user_query": message,
        "trip_context": dict(trip_context or {}),
        "existing_itinerary": existing_itinerary,
        "structured_itinerary": None,
        "flight_results": [],
        "flight_note": "",
        "destination_research": [],
        "hotel_research": [],
        "weather_tips_research": [],
        "recommended_hotels": [],
        "travel_tips": [],
        "budget_breakdown": None,
        "sources": [],
        "agent_trace": [],
        "final_response": "",
    }
    if forced_intent:
        state["intent"] = forced_intent
    return state


def _extract_result(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "reply": state.get("final_response") or "",
        "intent": state.get("intent") or "chat",
        "trip_context": state.get("trip_context") or {},
        "itinerary": state.get("structured_itinerary"),
        "flights": state.get("flight_results") or [],
        "flight_note": state.get("flight_note") or "",
        "hotels": state.get("recommended_hotels") or [],
        "budget": state.get("budget_breakdown"),
        "tips": state.get("travel_tips") or [],
        "sources": state.get("sources") or [],
        "agent_trace": state.get("agent_trace") or [],
    }


def run_trip_agent(
    message: str,
    thread_id: str,
    trip_id: Optional[str] = None,
    trip_context: Optional[dict[str, Any]] = None,
    existing_itinerary: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Execute the TripMate AI LangGraph workflow synchronously."""
    graph = _get_compiled_graph()
    config = {"configurable": {"thread_id": thread_id}}
    init_state = _initial_state(
        message=message,
        thread_id=thread_id,
        trip_id=trip_id,
        trip_context=trip_context,
        existing_itinerary=existing_itinerary,
    )
    final_state = graph.invoke(init_state, config=config)
    return _extract_result(final_state)


NODE_LABELS = {
    "supervisor": "Supervisor",
    "flight_agent": "Flight Agent",
    "research_agent": "Research Agent",
    "itinerary_agent": "Itinerary Agent",
    "budget_agent": "Budget Agent",
    "responder": "Responder",
}


def stream_trip_agent(
    message: str,
    thread_id: str,
    trip_id: Optional[str] = None,
    trip_context: Optional[dict[str, Any]] = None,
    existing_itinerary: Optional[dict[str, Any]] = None,
) -> Generator[dict[str, Any], None, None]:
    """Yield live progress events from the LangGraph workflow followed by the final payload."""
    graph = _get_compiled_graph()
    config = {"configurable": {"thread_id": thread_id}}
    init_state = _initial_state(
        message=message,
        thread_id=thread_id,
        trip_id=trip_id,
        trip_context=trip_context,
        existing_itinerary=existing_itinerary,
    )

    merged: dict[str, Any] = dict(init_state)
    yield {"event": "agent_start", "agent": "Supervisor", "message": "Analyzing your travel request..."}

    for chunk in graph.stream(init_state, config=config, stream_mode="updates"):
        if not isinstance(chunk, dict):
            continue
        for node_name, delta in chunk.items():
            if not isinstance(delta, dict):
                continue
            merged.update(delta)
            trace = delta.get("agent_trace") or []
            latest_step = trace[-1] if trace else {
                "agent": NODE_LABELS.get(node_name, node_name),
                "status": "done",
                "summary": "Completed step",
                "duration_ms": 0,
            }
            yield {"event": "agent_step", **latest_step}

    yield {"event": "result", "data": _extract_result(merged)}
