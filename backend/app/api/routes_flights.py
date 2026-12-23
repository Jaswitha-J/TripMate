"""Flight search, status tracking, and airport autocomplete endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query

from backend.app.services.aviation_service import get_aviation_service
from backend.app.services.trip_helpers import search_airports

router = APIRouter(prefix="/api/flights", tags=["flights"])


@router.get("/airports")
def list_airports(
    q: str = Query(default="", max_length=60),
    limit: int = Query(default=8, ge=1, le=25),
) -> dict:
    return {"airports": search_airports(q, limit=limit)}


@router.get("/search")
def search_flights(
    origin: str = Query(..., min_length=2, max_length=80),
    destination: str = Query(..., min_length=2, max_length=80),
    date: Optional[str] = Query(default=None, max_length=32),
    limit: int = Query(default=6, ge=1, le=20),
) -> dict:
    svc = get_aviation_service()
    return svc.search_flights(origin=origin, destination=destination, flight_date=date, limit=limit)


@router.get("/status/{flight_iata}")
def flight_status(flight_iata: str) -> dict:
    svc = get_aviation_service()
    return svc.get_flight_status(flight_iata)
