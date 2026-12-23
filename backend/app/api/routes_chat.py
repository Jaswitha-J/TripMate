"""Conversation threads, synchronous chat, and SSE streaming agent endpoints."""

from __future__ import annotations

import json
import logging
from typing import Any, Generator, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.agents.graph import run_trip_agent, stream_trip_agent
from backend.app.db import repository as repo
from backend.app.db.database import get_db, session_scope
from backend.app.services.trip_helpers import generate_smart_packing_list

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["chat"])


class ThreadCreatePayload(BaseModel):
    title: str = Field(default="New Trip Chat", max_length=200)
    trip_id: Optional[str] = None


class ChatRequestPayload(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    thread_id: Optional[str] = None
    trip_id: Optional[str] = None
    trip_context: Optional[dict[str, Any]] = None


def _sync_trip_from_result(
    db: Session,
    thread_id: str,
    trip_id: Optional[str],
    result: dict[str, Any],
) -> Optional[dict[str, Any]]:
    """Create or update the linked Trip record whenever the agent produces structured artifacts."""
    ctx = result.get("trip_context") or {}
    itinerary = result.get("itinerary")
    flights = result.get("flights") or []
    hotels = result.get("hotels") or []
    budget = result.get("budget")
    tips = result.get("tips") or []
    sources = result.get("sources") or []

    trip = repo.get_trip(db, trip_id) if trip_id else None
    thread = repo.get_thread(db, thread_id)
    if not trip and thread and thread.trip_id:
        trip = repo.get_trip(db, thread.trip_id)

    has_meaningful_data = bool(itinerary or hotels or (budget and ctx.get("destination")) or (flights and ctx.get("destination")))

    if not trip and has_meaningful_data and ctx.get("destination"):
        title = (itinerary or {}).get("title") or f"{ctx.get('duration_days', 3)}-Day {ctx['destination']} Trip"
        trip = repo.create_trip(
            db,
            {
                "title": title,
                "origin": ctx.get("origin"),
                "destination": str(ctx["destination"]),
                "start_date": ctx.get("start_date"),
                "end_date": ctx.get("end_date"),
                "duration_days": int(ctx.get("duration_days") or 3),
                "travelers": int(ctx.get("travelers") or 1),
                "budget_level": ctx.get("budget_level") or "moderate",
                "total_budget": ctx.get("total_budget"),
                "currency": ctx.get("currency") or "USD",
                "interests": ctx.get("interests") or [],
                "status": "ready" if itinerary else "planning",
                "summary": (itinerary or {}).get("overview"),
                "itinerary": itinerary,
                "flights": flights,
                "hotels": hotels,
                "budget": budget,
                "tips": tips,
                "sources": sources,
            },
        )
        packing = generate_smart_packing_list(
            destination=trip.destination,
            duration_days=trip.duration_days,
            interests=trip.interests,
            budget_level=trip.budget_level,
        )
        repo.replace_packing_items(db, trip.id, packing)
        if thread:
            repo.update_thread(db, thread, title=title, trip_id=trip.id)
        return (repo.get_trip(db, trip.id) or trip).to_dict()

    if trip:
        updates: dict[str, Any] = {}
        for key in ("origin", "destination", "start_date", "end_date", "duration_days", "travelers", "budget_level", "total_budget", "currency", "interests"):
            if ctx.get(key) not in (None, "", []):
                updates[key] = ctx[key]
        if itinerary:
            updates["itinerary"] = itinerary
            updates["status"] = "ready"
            if itinerary.get("title"):
                updates["title"] = itinerary["title"]
            if itinerary.get("overview"):
                updates["summary"] = itinerary["overview"]
        if flights:
            updates["flights"] = flights
        if hotels:
            updates["hotels"] = hotels
        if budget:
            updates["budget"] = budget
        if tips:
            updates["tips"] = tips
        if sources:
            updates["sources"] = sources

        if updates:
            trip = repo.update_trip(db, trip, updates)
            if thread and updates.get("title"):
                repo.update_thread(db, thread, title=updates["title"], trip_id=trip.id)
        return trip.to_dict()

    return None


def _prepare_context(db: Session, payload: ChatRequestPayload) -> tuple[str, Optional[str], dict[str, Any], Optional[dict[str, Any]]]:
    """Ensure thread exists, persist user message, and assemble context."""
    thread = repo.get_thread(db, payload.thread_id) if payload.thread_id else None
    if not thread:
        title = payload.message.strip()[:56] or "New Trip Chat"
        thread = repo.create_thread(db, title=title, trip_id=payload.trip_id)

    trip_id = payload.trip_id or thread.trip_id
    trip = repo.get_trip(db, trip_id) if trip_id else None

    ctx: dict[str, Any] = {}
    existing_itinerary: Optional[dict[str, Any]] = None
    if trip:
        ctx.update(
            {
                "origin": trip.origin,
                "destination": trip.destination,
                "start_date": trip.start_date,
                "end_date": trip.end_date,
                "duration_days": trip.duration_days,
                "travelers": trip.travelers,
                "budget_level": trip.budget_level,
                "total_budget": trip.total_budget,
                "currency": trip.currency,
                "interests": trip.interests or [],
            }
        )
        existing_itinerary = trip.itinerary_json

    if payload.trip_context:
        for k, v in payload.trip_context.items():
            if v not in (None, "", []):
                ctx[k] = v

    repo.add_message(db, thread.id, role="user", content=payload.message.strip())
    return thread.id, (trip.id if trip else trip_id), ctx, existing_itinerary


@router.get("/threads")
def list_threads(db: Session = Depends(get_db)) -> dict:
    threads = repo.list_threads(db)
    return {"threads": [t.to_dict(include_messages=False) for t in threads]}


@router.post("/threads", status_code=201)
def create_thread(payload: ThreadCreatePayload, db: Session = Depends(get_db)) -> dict:
    thread = repo.create_thread(db, title=payload.title, trip_id=payload.trip_id)
    return thread.to_dict(include_messages=True)


@router.get("/threads/{thread_id}")
def get_thread(thread_id: str, db: Session = Depends(get_db)) -> dict:
    thread = repo.get_thread(db, thread_id)
    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")
    data = thread.to_dict(include_messages=True)
    if thread.trip_id:
        trip = repo.get_trip(db, thread.trip_id)
        data["trip"] = trip.to_dict() if trip else None
    return data


@router.delete("/threads/{thread_id}")
def delete_thread(thread_id: str, db: Session = Depends(get_db)) -> dict:
    thread = repo.get_thread(db, thread_id)
    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")
    repo.delete_thread(db, thread)
    return {"deleted": True, "id": thread_id}


@router.post("/chat")
def chat_sync(payload: ChatRequestPayload, db: Session = Depends(get_db)) -> dict:
    thread_id, trip_id, ctx, existing_itinerary = _prepare_context(db, payload)
    result = run_trip_agent(
        message=payload.message.strip(),
        thread_id=thread_id,
        trip_id=trip_id,
        trip_context=ctx,
        existing_itinerary=existing_itinerary,
    )
    msg = repo.add_message(
        db,
        thread_id,
        role="assistant",
        content=result["reply"],
        agent_name="TripMate Multi-Agent",
        metadata={
            "intent": result["intent"],
            "agent_trace": result["agent_trace"],
            "sources": result["sources"],
            "flight_note": result["flight_note"],
        },
    )
    trip_dict = _sync_trip_from_result(db, thread_id, trip_id, result)
    return {
        "thread_id": thread_id,
        "message": msg.to_dict(),
        "reply": result["reply"],
        "intent": result["intent"],
        "trip_context": result["trip_context"],
        "trip": trip_dict,
        "itinerary": result["itinerary"],
        "flights": result["flights"],
        "flight_note": result["flight_note"],
        "hotels": result["hotels"],
        "budget": result["budget"],
        "tips": result["tips"],
        "sources": result["sources"],
        "agent_trace": result["agent_trace"],
    }


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/chat/stream")
def chat_stream(payload: ChatRequestPayload) -> StreamingResponse:
    with session_scope() as db:
        thread_id, trip_id, ctx, existing_itinerary = _prepare_context(db, payload)

    def event_generator() -> Generator[str, None, None]:
        yield _sse("meta", {"thread_id": thread_id, "trip_id": trip_id})
        try:
            for item in stream_trip_agent(
                message=payload.message.strip(),
                thread_id=thread_id,
                trip_id=trip_id,
                trip_context=ctx,
                existing_itinerary=existing_itinerary,
            ):
                ev = item.get("event")
                if ev == "agent_start":
                    yield _sse("agent_start", item)
                elif ev == "agent_step":
                    yield _sse("agent_step", item)
                elif ev == "result":
                    result = item["data"]
                    with session_scope() as db:
                        msg = repo.add_message(
                            db,
                            thread_id,
                            role="assistant",
                            content=result["reply"],
                            agent_name="TripMate Multi-Agent",
                            metadata={
                                "intent": result["intent"],
                                "agent_trace": result["agent_trace"],
                                "sources": result["sources"],
                                "flight_note": result["flight_note"],
                            },
                        )
                        trip_dict = _sync_trip_from_result(db, thread_id, trip_id, result)
                        final_payload = {
                            "thread_id": thread_id,
                            "message": msg.to_dict(),
                            "reply": result["reply"],
                            "intent": result["intent"],
                            "trip_context": result["trip_context"],
                            "trip": trip_dict,
                            "itinerary": result["itinerary"],
                            "flights": result["flights"],
                            "flight_note": result["flight_note"],
                            "hotels": result["hotels"],
                            "budget": result["budget"],
                            "tips": result["tips"],
                            "sources": result["sources"],
                            "agent_trace": result["agent_trace"],
                        }
                    yield _sse("final", final_payload)
        except Exception as exc:
            logger.exception("SSE chat stream error")
            yield _sse("error", {"error": str(exc)[:300]})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
