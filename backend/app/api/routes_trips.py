"""CRUD, planning, export, and packing checklist endpoints for TripMate AI trips."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.agents.graph import run_trip_agent
from backend.app.db import repository as repo
from backend.app.db.database import get_db
from backend.app.services.trip_helpers import (
    calculate_duration_days,
    generate_smart_packing_list,
    render_trip_markdown,
)

router = APIRouter(prefix="/api/trips", tags=["trips"])


class TripCreatePayload(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)
    origin: Optional[str] = Field(default=None, max_length=120)
    destination: str = Field(..., min_length=2, max_length=120)
    start_date: Optional[str] = Field(default=None, max_length=32)
    end_date: Optional[str] = Field(default=None, max_length=32)
    duration_days: Optional[int] = Field(default=None, ge=1, le=30)
    travelers: int = Field(default=1, ge=1, le=25)
    budget_level: str = Field(default="moderate", pattern="^(budget|moderate|luxury)$")
    total_budget: Optional[float] = Field(default=None, gt=0)
    currency: str = Field(default="USD", min_length=3, max_length=8)
    interests: list[str] = Field(default_factory=list)
    auto_generate_packing: bool = True


class TripUpdatePayload(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)
    origin: Optional[str] = Field(default=None, max_length=120)
    destination: Optional[str] = Field(default=None, max_length=120)
    start_date: Optional[str] = Field(default=None, max_length=32)
    end_date: Optional[str] = Field(default=None, max_length=32)
    duration_days: Optional[int] = Field(default=None, ge=1, le=30)
    travelers: Optional[int] = Field(default=None, ge=1, le=25)
    budget_level: Optional[str] = Field(default=None, pattern="^(budget|moderate|luxury)$")
    total_budget: Optional[float] = Field(default=None, gt=0)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=8)
    interests: Optional[list[str]] = None
    status: Optional[str] = Field(default=None, pattern="^(planning|ready|booked|archived)$")
    summary: Optional[str] = None
    itinerary: Optional[dict[str, Any]] = None
    flights: Optional[list[dict[str, Any]]] = None
    hotels: Optional[list[dict[str, Any]]] = None
    budget: Optional[dict[str, Any]] = None
    tips: Optional[list[str]] = None


class PackingItemCreatePayload(BaseModel):
    category: str = Field(default="Essentials", max_length=64)
    item: str = Field(..., min_length=1, max_length=200)


class PackingItemUpdatePayload(BaseModel):
    packed: Optional[bool] = None
    category: Optional[str] = Field(default=None, max_length=64)
    item: Optional[str] = Field(default=None, max_length=200)


class PlanPromptPayload(BaseModel):
    notes: Optional[str] = Field(default=None, max_length=1200)


@router.get("")
def list_trips(
    search: Optional[str] = Query(default=None, max_length=100),
    status: Optional[str] = Query(default=None, max_length=32),
    db: Session = Depends(get_db),
) -> dict:
    trips = repo.list_trips(db, search=search, status=status)
    return {"trips": [t.to_summary() for t in trips]}


@router.post("", status_code=201)
def create_trip(payload: TripCreatePayload, db: Session = Depends(get_db)) -> dict:
    data = payload.model_dump()
    duration = data.get("duration_days") or calculate_duration_days(
        data.get("start_date"), data.get("end_date"), default=3
    )
    data["duration_days"] = duration
    if not data.get("title"):
        data["title"] = f"{duration}-Day {data['destination']} Trip"

    trip = repo.create_trip(db, data)
    if payload.auto_generate_packing:
        packing = generate_smart_packing_list(
            destination=trip.destination,
            duration_days=trip.duration_days,
            interests=trip.interests,
            budget_level=trip.budget_level,
        )
        repo.replace_packing_items(db, trip.id, packing)
        trip = repo.get_trip(db, trip.id) or trip

    # Create a paired chat thread for seamless Studio experience
    thread = repo.create_thread(db, title=trip.title, trip_id=trip.id)
    result = trip.to_dict()
    result["active_thread_id"] = thread.id
    return result


@router.get("/{trip_id}")
def get_trip(trip_id: str, db: Session = Depends(get_db)) -> dict:
    trip = repo.get_trip(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    return trip.to_dict()


@router.patch("/{trip_id}")
def update_trip(trip_id: str, payload: TripUpdatePayload, db: Session = Depends(get_db)) -> dict:
    trip = repo.get_trip(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    updates = payload.model_dump(exclude_unset=True)
    if "start_date" in updates or "end_date" in updates:
        s = updates.get("start_date", trip.start_date)
        e = updates.get("end_date", trip.end_date)
        if s and e and "duration_days" not in updates:
            updates["duration_days"] = calculate_duration_days(s, e, trip.duration_days)
    updated = repo.update_trip(db, trip, updates)
    return updated.to_dict()


@router.delete("/{trip_id}")
def delete_trip(trip_id: str, db: Session = Depends(get_db)) -> dict:
    trip = repo.get_trip(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    repo.delete_trip(db, trip)
    return {"deleted": True, "id": trip_id}


@router.post("/{trip_id}/plan")
def plan_trip(
    trip_id: str,
    payload: Optional[PlanPromptPayload] = None,
    db: Session = Depends(get_db),
) -> dict:
    """Trigger the full LangGraph multi-agent pipeline for a saved trip."""
    trip = repo.get_trip(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    thread = trip.threads[0] if trip.threads else repo.create_thread(db, title=trip.title, trip_id=trip.id)

    origin_clause = f" from {trip.origin}" if trip.origin else ""
    date_clause = f" from {trip.start_date} to {trip.end_date}" if trip.start_date and trip.end_date else ""
    budget_clause = (
        f" with a target budget of {trip.total_budget} {trip.currency}"
        if trip.total_budget
        else f" on a {trip.budget_level} budget ({trip.currency})"
    )
    interest_clause = f" focused on {', '.join(trip.interests)}" if trip.interests else ""
    extra = f" Extra notes: {payload.notes}" if payload and payload.notes else ""
    prompt = (
        f"Plan a complete {trip.duration_days}-day trip{origin_clause} to {trip.destination}{date_clause} "
        f"for {trip.travelers} traveler(s){budget_clause}{interest_clause}.{extra}"
    )

    trip_context = {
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

    repo.add_message(db, thread.id, role="user", content=prompt)
    result = run_trip_agent(
        message=prompt,
        thread_id=thread.id,
        trip_id=trip.id,
        trip_context=trip_context,
        existing_itinerary=trip.itinerary_json,
    )
    repo.add_message(
        db,
        thread.id,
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

    updates: dict[str, Any] = {"status": "ready"}
    if result.get("itinerary"):
        updates["itinerary"] = result["itinerary"]
        if result["itinerary"].get("overview"):
            updates["summary"] = result["itinerary"]["overview"]
        if result["itinerary"].get("title"):
            updates["title"] = result["itinerary"]["title"]
    if result.get("flights"):
        updates["flights"] = result["flights"]
    if result.get("hotels"):
        updates["hotels"] = result["hotels"]
    if result.get("budget"):
        updates["budget"] = result["budget"]
    if result.get("tips"):
        updates["tips"] = result["tips"]
    if result.get("sources"):
        updates["sources"] = result["sources"]

    updated_trip = repo.update_trip(db, trip, updates)
    return {
        "trip": updated_trip.to_dict(),
        "thread_id": thread.id,
        "reply": result["reply"],
        "agent_trace": result["agent_trace"],
        "flight_note": result["flight_note"],
    }


@router.get("/{trip_id}/export")
def export_trip_markdown(trip_id: str, db: Session = Depends(get_db)) -> Response:
    trip = repo.get_trip(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    md = render_trip_markdown(trip.to_dict())
    slug = "".join(c.lower() if c.isalnum() else "-" for c in trip.destination).strip("-") or "trip"
    filename = f"tripmate-{slug}.md"
    return Response(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---- Packing Checklist -----------------------------------------------------


@router.get("/{trip_id}/packing")
def get_packing_list(trip_id: str, db: Session = Depends(get_db)) -> dict:
    trip = repo.get_trip(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    items = repo.list_packing_items(db, trip_id)
    return {"items": [i.to_dict() for i in items]}


@router.post("/{trip_id}/packing", status_code=201)
def create_packing_item(
    trip_id: str, payload: PackingItemCreatePayload, db: Session = Depends(get_db)
) -> dict:
    trip = repo.get_trip(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    record = repo.add_packing_item(db, trip_id, payload.category, payload.item)
    return record.to_dict()


@router.post("/{trip_id}/packing/generate")
def generate_packing(trip_id: str, db: Session = Depends(get_db)) -> dict:
    trip = repo.get_trip(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    generated = generate_smart_packing_list(
        destination=trip.destination,
        duration_days=trip.duration_days,
        interests=trip.interests,
        budget_level=trip.budget_level,
    )
    items = repo.replace_packing_items(db, trip_id, generated)
    return {"items": [i.to_dict() for i in items]}


@router.patch("/{trip_id}/packing/{item_id}")
def update_packing(
    trip_id: str,
    item_id: str,
    payload: PackingItemUpdatePayload,
    db: Session = Depends(get_db),
) -> dict:
    record = repo.get_packing_item(db, item_id, trip_id=trip_id)
    if not record:
        raise HTTPException(status_code=404, detail="Packing item not found")
    updated = repo.update_packing_item(db, record, payload.model_dump(exclude_unset=True))
    return updated.to_dict()


@router.delete("/{trip_id}/packing/{item_id}")
def delete_packing(trip_id: str, item_id: str, db: Session = Depends(get_db)) -> dict:
    record = repo.get_packing_item(db, item_id, trip_id=trip_id)
    if not record:
        raise HTTPException(status_code=404, detail="Packing item not found")
    repo.delete_packing_item(db, record)
    return {"deleted": True, "id": item_id}
