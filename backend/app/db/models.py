"""SQLAlchemy 2.0 ORM models for TripMate AI (PostgreSQL & SQLite compatible)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    """Base declarative class for all ORM entities."""


class Trip(Base):
    """Persisted trip plan containing context, itinerary, flights, hotels, and budget."""

    __tablename__ = "trips"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    origin: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    destination: Mapped[str] = mapped_column(String(120), nullable=False)
    start_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    end_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    travelers: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    budget_level: Mapped[str] = mapped_column(String(32), nullable=False, default="moderate")
    total_budget: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    interests: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="planning")
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    itinerary_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    flights_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    hotels_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    budget_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    tips_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    sources_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    threads: Mapped[list["ChatThread"]] = relationship(
        "ChatThread", back_populates="trip", cascade="all, delete-orphan"
    )
    packing_items: Mapped[list["PackingItem"]] = relationship(
        "PackingItem",
        back_populates="trip",
        cascade="all, delete-orphan",
        order_by="PackingItem.category, PackingItem.created_at",
    )

    def to_summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "origin": self.origin,
            "destination": self.destination,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "duration_days": self.duration_days,
            "travelers": self.travelers,
            "budget_level": self.budget_level,
            "total_budget": self.total_budget,
            "currency": self.currency,
            "interests": self.interests or [],
            "status": self.status,
            "summary": self.summary,
            "has_itinerary": bool(self.itinerary_json and self.itinerary_json.get("days")),
            "days_count": len((self.itinerary_json or {}).get("days", [])),
            "flights_count": len(self.flights_json or []),
            "packing_total": len(self.packing_items or []),
            "packing_packed": sum(1 for item in (self.packing_items or []) if item.packed),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def to_dict(self, include_relations: bool = True) -> dict[str, Any]:
        data = self.to_summary()
        data.update(
            {
                "itinerary": self.itinerary_json,
                "flights": self.flights_json or [],
                "hotels": self.hotels_json or [],
                "budget": self.budget_json,
                "tips": self.tips_json or [],
                "sources": self.sources_json or [],
            }
        )
        if include_relations:
            data["packing_items"] = [p.to_dict() for p in (self.packing_items or [])]
            data["thread_ids"] = [t.id for t in (self.threads or [])]
        return data


class ChatThread(Base):
    """Conversation thread mapped to LangGraph `thread_id`."""

    __tablename__ = "chat_threads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    trip_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("trips.id", ondelete="CASCADE"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New Trip Chat")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    trip: Mapped[Optional[Trip]] = relationship("Trip", back_populates="threads")
    messages: Mapped[list["ChatMessage"]] = relationship(
        "ChatMessage",
        back_populates="thread",
        cascade="all, delete-orphan",
        order_by="ChatMessage.created_at",
    )

    def to_dict(self, include_messages: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "trip_id": self.trip_id,
            "title": self.title,
            "message_count": len(self.messages or []),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_messages:
            data["messages"] = [m.to_dict() for m in (self.messages or [])]
        return data


class ChatMessage(Base):
    """Individual user or assistant message in a conversation thread."""

    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    thread_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("chat_threads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    agent_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    thread: Mapped[ChatThread] = relationship("ChatThread", back_populates="messages")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "thread_id": self.thread_id,
            "role": self.role,
            "content": self.content,
            "agent_name": self.agent_name,
            "metadata": self.metadata_json or {},
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class PackingItem(Base):
    """Packing checklist item belonging to a trip."""

    __tablename__ = "packing_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    trip_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="Essentials")
    item: Mapped[str] = mapped_column(String(200), nullable=False)
    packed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    trip: Mapped[Trip] = relationship("Trip", back_populates="packing_items")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "trip_id": self.trip_id,
            "category": self.category,
            "item": self.item,
            "packed": bool(self.packed),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
