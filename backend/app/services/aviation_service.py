"""AviationStack live flight lookup & tracking service for TripMate AI."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

import httpx

from backend.app.config import get_settings
from backend.app.services.trip_helpers import resolve_iata

logger = logging.getLogger(__name__)


def _format_iso_time(raw: Optional[str]) -> str:
    if not raw:
        return "TBD"
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.strftime("%b %d, %H:%M")
    except ValueError:
        return raw[:16].replace("T", " ")


def _compute_duration(dep_iso: Optional[str], arr_iso: Optional[str]) -> Optional[str]:
    if not dep_iso or not arr_iso:
        return None
    try:
        dep_dt = datetime.fromisoformat(dep_iso.replace("Z", "+00:00"))
        arr_dt = datetime.fromisoformat(arr_iso.replace("Z", "+00:00"))
        minutes = int((arr_dt - dep_dt).total_seconds() // 60)
        if minutes <= 0 or minutes > 60 * 36:
            return None
        hrs, mins = divmod(minutes, 60)
        return f"{hrs}h {mins:02d}m"
    except ValueError:
        return None


def _normalize_flight(record: dict[str, Any]) -> dict[str, Any]:
    airline = record.get("airline") or {}
    flight = record.get("flight") or {}
    dep = record.get("departure") or {}
    arr = record.get("arrival") or {}

    dep_sched = dep.get("scheduled")
    arr_sched = arr.get("scheduled")

    return {
        "airline": airline.get("name") or "Unknown Airline",
        "airline_iata": airline.get("iata") or "",
        "flight_number": flight.get("number") or "",
        "flight_iata": flight.get("iata") or flight.get("icao") or "",
        "flight_date": record.get("flight_date") or "",
        "status": record.get("flight_status") or "scheduled",
        "duration": _compute_duration(dep_sched, arr_sched),
        "departure": {
            "airport": dep.get("airport") or "",
            "iata": dep.get("iata") or "",
            "terminal": dep.get("terminal"),
            "gate": dep.get("gate"),
            "delay": dep.get("delay"),
            "scheduled": dep_sched,
            "estimated": dep.get("estimated"),
            "scheduled_display": _format_iso_time(dep_sched),
        },
        "arrival": {
            "airport": arr.get("airport") or "",
            "iata": arr.get("iata") or "",
            "terminal": arr.get("terminal"),
            "gate": arr.get("gate"),
            "delay": arr.get("delay"),
            "scheduled": arr_sched,
            "estimated": arr.get("estimated"),
            "scheduled_display": _format_iso_time(arr_sched),
        },
        "source": "aviationstack",
    }


class AviationStackService:
    """Client for the AviationStack `/v1/flights` endpoint."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None) -> None:
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else settings.aviationstack_api_key).strip()
        self.base_url = (base_url or settings.aviationstack_base_url).rstrip("/")

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _request_flights(self, params: dict[str, Any]) -> tuple[list[dict[str, Any]], Optional[str], Optional[str]]:
        query_params = {"access_key": self.api_key, **params}
        url = f"{self.base_url}/flights"
        try:
            with httpx.Client(timeout=12.0) as client:
                resp = client.get(url, params=query_params)
            payload = resp.json() if resp.content else {}
        except Exception as exc:
            logger.warning("AviationStack request failed: %s", exc)
            return [], "network_error", f"Could not reach AviationStack API: {str(exc)[:160]}"

        if "error" in payload:
            err = payload["error"]
            code = str(err.get("code") or "api_error")
            info = str(err.get("message") or "AviationStack returned an error.")
            return [], code, info

        if resp.status_code >= 400:
            return [], f"http_{resp.status_code}", f"AviationStack HTTP {resp.status_code}"

        records = payload.get("data") or []
        return [_normalize_flight(r) for r in records if isinstance(r, dict)], None, None

    def search_flights(
        self,
        origin: str,
        destination: str,
        flight_date: Optional[str] = None,
        limit: int = 6,
    ) -> dict[str, Any]:
        dep_iata = resolve_iata(origin)
        arr_iata = resolve_iata(destination)

        if not self.configured:
            return {
                "origin_iata": dep_iata,
                "destination_iata": arr_iata,
                "flights": [],
                "source": "unavailable",
                "note": "AVIATIONSTACK_API_KEY is not configured.",
            }

        if not dep_iata or not arr_iata:
            missing = []
            if not dep_iata:
                missing.append(f"origin '{origin}'")
            if not arr_iata:
                missing.append(f"destination '{destination}'")
            return {
                "origin_iata": dep_iata,
                "destination_iata": arr_iata,
                "flights": [],
                "source": "resolution_needed",
                "note": f"Could not resolve IATA airport code for {', '.join(missing)}. Try a 3-letter code like HYD or NRT.",
            }

        params: dict[str, Any] = {
            "dep_iata": dep_iata,
            "arr_iata": arr_iata,
            "limit": max(1, min(20, limit)),
        }
        note_parts: list[str] = []
        if flight_date:
            params["flight_date"] = flight_date[:10]

        flights, err_code, err_msg = self._request_flights(params)

        # Free AviationStack plans restrict `flight_date` / future dates; retry live route schedule.
        if err_code in ("function_access_restricted", "invalid_flight_date") and "flight_date" in params:
            params.pop("flight_date", None)
            note_parts.append(
                "Note: AviationStack plan restricts historical/future date filtering; showing current live route flights."
            )
            flights, err_code, err_msg = self._request_flights(params)

        if err_code:
            return {
                "origin_iata": dep_iata,
                "destination_iata": arr_iata,
                "flights": [],
                "source": "unavailable",
                "note": err_msg or "AviationStack request failed.",
            }

        if not flights:
            return {
                "origin_iata": dep_iata,
                "destination_iata": arr_iata,
                "flights": [],
                "source": "aviationstack",
                "note": (
                    f"No active flights returned right now for {dep_iata} → {arr_iata}. "
                    "Try a major hub pair (e.g., DEL → BOM or LHR → JFK) or check again closer to departure."
                ),
            }

        note = f"Live AviationStack data for {dep_iata} → {arr_iata} ({len(flights)} flight(s))."
        if note_parts:
            note = f"{note} {' '.join(note_parts)}"

        return {
            "origin_iata": dep_iata,
            "destination_iata": arr_iata,
            "flights": flights,
            "source": "aviationstack",
            "note": note,
        }

    def get_flight_status(self, flight_iata: str) -> dict[str, Any]:
        code = (flight_iata or "").strip().upper().replace(" ", "")
        if not self.configured:
            return {
                "flight_iata": code,
                "flights": [],
                "source": "unavailable",
                "note": "AVIATIONSTACK_API_KEY is not configured.",
            }
        if not code:
            return {
                "flight_iata": code,
                "flights": [],
                "source": "invalid",
                "note": "Provide a flight IATA code such as AI101, 6E204, or EK525.",
            }

        flights, err_code, err_msg = self._request_flights({"flight_iata": code, "limit": 5})
        if err_code:
            return {
                "flight_iata": code,
                "flights": [],
                "source": "unavailable",
                "note": err_msg or "AviationStack request failed.",
            }
        return {
            "flight_iata": code,
            "flights": flights,
            "source": "aviationstack",
            "note": (
                f"Found {len(flights)} status record(s) for flight {code}."
                if flights
                else f"No live status found for flight {code} right now."
            ),
        }


def get_aviation_service() -> AviationStackService:
    return AviationStackService()
