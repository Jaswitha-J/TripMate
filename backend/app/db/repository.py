"""Repository helpers for Trip, ChatThread, ChatMessage, and PackingItem."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from backend.app.db.models import ChatMessage, ChatThread, PackingItem, Trip


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---- Trips -----------------------------------------------------------------


def list_trips(db: Session, search: Optional[str] = None, status: Optional[str] = None) -> list[Trip]:
    stmt = (
        select(Trip)
        .options(selectinload(Trip.packing_items))
        .order_by(desc(Trip.updated_at))
    )
    trips = list(db.scalars(stmt).all())
    if status and status != "all":
        trips = [t for t in trips if t.status == status]
    if search:
        needle = search.lower().strip()
        trips = [
            t
            for t in trips
            if needle in (t.title or "").lower()
            or needle in (t.destination or "").lower()
            or needle in (t.origin or "").lower()
        ]
    return trips


def get_trip(db: Session, trip_id: str) -> Optional[Trip]:
    stmt = (
        select(Trip)
        .where(Trip.id == trip_id)
        .options(selectinload(Trip.packing_items), selectinload(Trip.threads))
        .execution_options(populate_existing=True)
    )
    return db.scalars(stmt).first()


def create_trip(db: Session, data: dict[str, Any]) -> Trip:
    trip = Trip(
        title=data.get("title") or f"Trip to {data['destination']}",
        origin=data.get("origin"),
        destination=data["destination"],
        start_date=data.get("start_date"),
        end_date=data.get("end_date"),
        duration_days=int(data.get("duration_days") or 3),
        travelers=int(data.get("travelers") or 1),
        budget_level=data.get("budget_level") or "moderate",
        total_budget=data.get("total_budget"),
        currency=(data.get("currency") or "USD").upper(),
        interests=list(data.get("interests") or []),
        status=data.get("status") or "planning",
        summary=data.get("summary"),
        itinerary_json=data.get("itinerary"),
        flights_json=list(data.get("flights") or []),
        hotels_json=list(data.get("hotels") or []),
        budget_json=data.get("budget"),
        tips_json=list(data.get("tips") or []),
        sources_json=list(data.get("sources") or []),
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    return get_trip(db, trip.id) or trip


def update_trip(db: Session, trip: Trip, updates: dict[str, Any]) -> Trip:
    field_map = {
        "title": "title",
        "origin": "origin",
        "destination": "destination",
        "start_date": "start_date",
        "end_date": "end_date",
        "duration_days": "duration_days",
        "travelers": "travelers",
        "budget_level": "budget_level",
        "total_budget": "total_budget",
        "currency": "currency",
        "interests": "interests",
        "status": "status",
        "summary": "summary",
        "itinerary": "itinerary_json",
        "flights": "flights_json",
        "hotels": "hotels_json",
        "budget": "budget_json",
        "tips": "tips_json",
        "sources": "sources_json",
    }
    for key, attr in field_map.items():
        if key in updates and updates[key] is not None:
            val = updates[key]
            if key == "currency" and isinstance(val, str):
                val = val.upper()
            setattr(trip, attr, val)
    trip.updated_at = _utcnow()
    db.commit()
    return get_trip(db, trip.id) or trip


def delete_trip(db: Session, trip: Trip) -> None:
    db.delete(trip)
    db.commit()


# ---- Threads & Messages ----------------------------------------------------


def list_threads(db: Session) -> list[ChatThread]:
    stmt = (
        select(ChatThread)
        .options(selectinload(ChatThread.messages))
        .order_by(desc(ChatThread.updated_at))
    )
    return list(db.scalars(stmt).all())


def get_thread(db: Session, thread_id: str) -> Optional[ChatThread]:
    stmt = (
        select(ChatThread)
        .where(ChatThread.id == thread_id)
        .options(selectinload(ChatThread.messages))
        .execution_options(populate_existing=True)
    )
    return db.scalars(stmt).first()


def create_thread(
    db: Session,
    title: str = "New Trip Chat",
    trip_id: Optional[str] = None,
    thread_id: Optional[str] = None,
) -> ChatThread:
    kwargs: dict[str, Any] = {"title": title, "trip_id": trip_id}
    if thread_id:
        kwargs["id"] = thread_id
    thread = ChatThread(**kwargs)
    db.add(thread)
    db.commit()
    return get_thread(db, thread.id) or thread


def update_thread(
    db: Session,
    thread: ChatThread,
    title: Optional[str] = None,
    trip_id: Optional[str] = None,
) -> ChatThread:
    if title:
        thread.title = title[:200]
    if trip_id is not None:
        thread.trip_id = trip_id
    thread.updated_at = _utcnow()
    db.commit()
    return get_thread(db, thread.id) or thread


def delete_thread(db: Session, thread: ChatThread) -> None:
    db.delete(thread)
    db.commit()


def add_message(
    db: Session,
    thread_id: str,
    role: str,
    content: str,
    agent_name: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ChatMessage:
    msg = ChatMessage(
        thread_id=thread_id,
        role=role,
        content=content,
        agent_name=agent_name,
        metadata_json=metadata or {},
    )
    db.add(msg)
    thread = db.get(ChatThread, thread_id)
    if thread:
        thread.updated_at = _utcnow()
    db.commit()
    db.refresh(msg)
    return msg


# ---- Packing Items ---------------------------------------------------------


def list_packing_items(db: Session, trip_id: str) -> list[PackingItem]:
    stmt = (
        select(PackingItem)
        .where(PackingItem.trip_id == trip_id)
        .order_by(PackingItem.category, PackingItem.created_at)
    )
    return list(db.scalars(stmt).all())


def add_packing_item(db: Session, trip_id: str, category: str, item: str) -> PackingItem:
    record = PackingItem(trip_id=trip_id, category=category or "Essentials", item=item.strip())
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def replace_packing_items(
    db: Session, trip_id: str, items: list[dict[str, str]]
) -> list[PackingItem]:
    existing = list_packing_items(db, trip_id)
    existing_keys = {(i.category.lower(), i.item.lower()) for i in existing}
    for entry in items:
        cat = (entry.get("category") or "Essentials").strip()
        label = (entry.get("item") or "").strip()
        if label and (cat.lower(), label.lower()) not in existing_keys:
            db.add(PackingItem(trip_id=trip_id, category=cat, item=label, packed=False))
            existing_keys.add((cat.lower(), label.lower()))
    db.commit()
    return list_packing_items(db, trip_id)


def get_packing_item(db: Session, item_id: str, trip_id: Optional[str] = None) -> Optional[PackingItem]:
    stmt = select(PackingItem).where(PackingItem.id == item_id)
    if trip_id:
        stmt = stmt.where(PackingItem.trip_id == trip_id)
    return db.scalars(stmt).first()


def update_packing_item(db: Session, record: PackingItem, updates: dict[str, Any]) -> PackingItem:
    if "packed" in updates and updates["packed"] is not None:
        record.packed = bool(updates["packed"])
    if "item" in updates and updates["item"]:
        record.item = str(updates["item"]).strip()
    if "category" in updates and updates["category"]:
        record.category = str(updates["category"]).strip()
    db.commit()
    db.refresh(record)
    return record


def delete_packing_item(db: Session, record: PackingItem) -> None:
    db.delete(record)
    db.commit()
