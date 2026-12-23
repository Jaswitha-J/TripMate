"""Specialized LangGraph agent nodes for TripMate AI."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Optional

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from backend.app.agents.state import TripMateState
from backend.app.services.aviation_service import get_aviation_service
from backend.app.services.llm import get_llm, is_groq_available
from backend.app.services.tavily_service import get_tavily_service
from backend.app.services.trip_helpers import (
    calculate_duration_days,
    estimate_budget_breakdown,
    extract_json_block,
    format_currency,
    resolve_iata,
)

logger = logging.getLogger(__name__)

VALID_INTENTS = {
    "plan_trip",
    "flights",
    "hotels",
    "refine_itinerary",
    "budget",
    "local_tips",
    "chat",
}

FLIGHT_CODE_RE = re.compile(r"\b([A-Z]{2}|[A-Z]\d|\d[A-Z])\s?(\d{2,4})\b")


def _trace_step(
    state: TripMateState,
    agent: str,
    status: str,
    summary: str,
    started_at: float,
) -> list[dict[str, Any]]:
    trace = list(state.get("agent_trace") or [])
    trace.append(
        {
            "agent": agent,
            "status": status,
            "summary": summary,
            "duration_ms": int((time.perf_counter() - started_at) * 1000),
        }
    )
    return trace


def _dedupe_sources(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for entry in items:
        url = str(entry.get("url") or "").strip()
        title = str(entry.get("title") or "").strip()
        key = url or title
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "title": title[:140] or "Source",
                "url": url,
                "source": entry.get("source") or "tavily",
            }
        )
    return out[:10]


def _extract_flight_code(query: str) -> Optional[str]:
    """Detect explicit flight IATA codes like AI101, 6E204, EK525, BA117."""
    # Only match if flight-related context exists or uppercase code pattern is unambiguous
    text = query.upper()
    has_flight_word = any(w in query.lower() for w in ("flight", "status", "track", "pnr", "airline", "gate"))
    for match in FLIGHT_CODE_RE.finditer(text):
        prefix, num = match.group(1), match.group(2)
        candidate = f"{prefix}{num}"
        # Skip common false positives like years or budgets
        if prefix in ("IN", "TO", "AT", "ON", "OF", "DAY", "RS", "US"):
            continue
        if has_flight_word or (any(c.isdigit() for c in prefix) or re.match(r"^[A-Z]{2}\d{2,4}$", match.group(0))):
            if not re.match(r"^\d+$", candidate):
                return candidate
    return None


def _heuristic_intent(query: str, existing_itinerary: Optional[dict[str, Any]]) -> str:
    q = query.lower()
    if any(w in q for w in ("track flight", "flight status", "flights from", "search flight", "find flight")) or (
        "flight" in q and ("from" in q or "status" in q or _extract_flight_code(query))
    ):
        return "flights"
    if existing_itinerary and any(
        w in q for w in ("swap", "replace", "change day", "update day", "move ", "make it more", "remove ", "add to day", "refine", "tweak")
    ):
        return "refine_itinerary"
    if any(w in q for w in ("plan", "itinerary", "trip to", "days in", "weekend in", "vacation", "holiday", "travel to", "visit ")):
        return "plan_trip"
    if any(w in q for w in ("hotel", "stay", "resort", "hostel", "where to stay", "accommodation")):
        return "hotels"
    if any(w in q for w in ("budget", "cost", "how much", "expense", "cheaper", "price breakdown")):
        return "budget"
    if any(w in q for w in ("weather", "visa", "best time", "local tips", "safety", "packing", "transport", "things to know")):
        return "local_tips"
    return "chat"


def _heuristic_context_patch(query: str) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    q = query.strip()

    days_match = re.search(r"\b(\d{1,2})\s*[- ]?\s*(?:day|days|night|nights)\b", q, re.IGNORECASE)
    if days_match:
        d = int(days_match.group(1))
        if 1 <= d <= 30:
            patch["duration_days"] = d + (1 if "night" in days_match.group(0).lower() and d < 30 else 0)
    elif "weekend" in q.lower():
        patch["duration_days"] = 3

    pax_match = re.search(r"\b(\d{1,2})\s*(?:people|travelers|travellers|adults|friends|pax|persons)\b", q, re.IGNORECASE)
    if pax_match:
        patch["travelers"] = max(1, min(20, int(pax_match.group(1))))
    elif "solo" in q.lower():
        patch["travelers"] = 1
    elif "couple" in q.lower() or "honeymoon" in q.lower():
        patch["travelers"] = 2

    if any(w in q.lower() for w in ("budget", "cheap", "backpack", "affordable", "low cost")):
        patch["budget_level"] = "budget"
    elif any(w in q.lower() for w in ("luxury", "5 star", "5-star", "splurge", "upscale", "honeymoon")):
        patch["budget_level"] = "luxury"

    # Budget amount & currency
    cur_map = {"$": "USD", "usd": "USD", "₹": "INR", "inr": "INR", "rs": "INR", "€": "EUR", "eur": "EUR", "£": "GBP", "gbp": "GBP"}
    budget_match = re.search(r"([$₹€£])\s*([\d,]+(?:\.\d+)?)\s*(k)?", q, re.IGNORECASE)
    if not budget_match:
        budget_match = re.search(r"\b([\d,]+(?:\.\d+)?)\s*(k)?\s*(usd|inr|eur|gbp|rs)\b", q, re.IGNORECASE)
        if budget_match:
            amt = float(budget_match.group(1).replace(",", ""))
            if budget_match.group(2):
                amt *= 1000
            patch["total_budget"] = amt
            patch["currency"] = cur_map.get(budget_match.group(3).lower(), "USD")
    else:
        amt = float(budget_match.group(2).replace(",", ""))
        if budget_match.group(3):
            amt *= 1000
        patch["total_budget"] = amt
        patch["currency"] = cur_map.get(budget_match.group(1), "USD")

    # Simple "from X to Y"
    route_match = re.search(r"\bfrom\s+([A-Za-z][A-Za-z\s]{1,25}?)\s+to\s+([A-Za-z][A-Za-z\s]{1,25}?)(?:[.,!?]|\s+(?:for|on|in|with|from|under|next|\d)|$)", q, re.IGNORECASE)
    if route_match:
        orig, dest = route_match.group(1).strip(), route_match.group(2).strip()
        if orig:
            patch["origin"] = orig
        if dest:
            patch["destination"] = dest
    else:
        dest_match = re.search(r"\b(?:to|in|visit)\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,2})", q)
        if dest_match:
            candidate = dest_match.group(1).strip()
            if candidate.lower() not in ("the", "a", "my", "me", "budget", "day", "days", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december", "january", "february"):
                patch["destination"] = candidate

    return patch


# ---- Nodes -----------------------------------------------------------------


def supervisor_node(state: TripMateState) -> dict[str, Any]:
    """Classify intent and extract/merge structured trip parameters."""
    t0 = time.perf_counter()
    query = (state.get("user_query") or "").strip()
    ctx = dict(state.get("trip_context") or {})
    existing_itinerary = state.get("existing_itinerary")

    heuristic_intent = _heuristic_intent(query, existing_itinerary)
    heuristic_patch = _heuristic_context_patch(query)

    intent = heuristic_intent
    extracted: dict[str, Any] = {}

    if is_groq_available() and query:
        try:
            llm = get_llm(temperature=0.0, max_tokens=450)
            sys_prompt = (
                "You are the TripMate AI Supervisor router. Classify the user's latest travel request "
                "and extract any updated trip parameters as strict JSON ONLY (no prose).\n"
                "Allowed intents: plan_trip, flights, hotels, refine_itinerary, budget, local_tips, chat.\n"
                "Use refine_itinerary if an existing itinerary is present and the user wants to modify/swap/adjust it.\n"
                "JSON schema:\n"
                "{\n"
                '  "intent": "...",\n'
                '  "origin": string or null,\n'
                '  "destination": string or null,\n'
                '  "start_date": "YYYY-MM-DD" or null,\n'
                '  "end_date": "YYYY-MM-DD" or null,\n'
                '  "duration_days": integer or null,\n'
                '  "travelers": integer or null,\n'
                '  "budget_level": "budget"|"moderate"|"luxury"|null,\n'
                '  "total_budget": number or null,\n'
                '  "currency": "USD"|"INR"|"EUR"|"GBP"|... or null,\n'
                '  "interests": [string] or null\n'
                "}"
            )
            user_prompt = (
                f"Current trip context: {json.dumps(ctx)}\n"
                f"Has existing itinerary: {bool(existing_itinerary)}\n"
                f"Latest user message: {query}"
            )
            resp = llm.invoke([SystemMessage(content=sys_prompt), HumanMessage(content=user_prompt)])
            parsed = extract_json_block(str(resp.content))
            if parsed:
                raw_intent = str(parsed.get("intent") or "").strip().lower()
                if raw_intent in VALID_INTENTS:
                    intent = raw_intent
                extracted = parsed
        except Exception as exc:
            logger.warning("Supervisor LLM fallback triggered: %s", exc)

    # Merge heuristic patch first, then LLM extraction (only non-null values)
    for source in (heuristic_patch, extracted):
        for key in (
            "origin",
            "destination",
            "start_date",
            "end_date",
            "duration_days",
            "travelers",
            "budget_level",
            "total_budget",
            "currency",
            "interests",
        ):
            val = source.get(key)
            if val is not None and val != "" and val != []:
                if key == "budget_level" and str(val).lower() not in ("budget", "moderate", "luxury"):
                    continue
                if key == "duration_days":
                    try:
                        ctx[key] = max(1, min(30, int(val)))
                    except (ValueError, TypeError):
                        continue
                elif key == "travelers":
                    try:
                        ctx[key] = max(1, min(25, int(val)))
                    except (ValueError, TypeError):
                        continue
                elif key == "total_budget":
                    try:
                        ctx[key] = float(val)
                    except (ValueError, TypeError):
                        continue
                elif key == "currency":
                    ctx[key] = str(val).upper()[:8]
                elif key == "interests" and isinstance(val, list):
                    ctx[key] = [str(x).strip() for x in val if str(x).strip()][:10]
                else:
                    ctx[key] = val

    # Keep duration synced with dates if both provided
    if ctx.get("start_date") and ctx.get("end_date"):
        ctx["duration_days"] = calculate_duration_days(
            str(ctx["start_date"]), str(ctx["end_date"]), int(ctx.get("duration_days") or 3)
        )
    ctx.setdefault("duration_days", 3)
    ctx.setdefault("travelers", 1)
    ctx.setdefault("budget_level", "moderate")
    ctx.setdefault("currency", "USD")

    # Safety: if refining without an itinerary, switch to plan_trip
    if intent == "refine_itinerary" and not existing_itinerary:
        intent = "plan_trip"

    summary = f"Intent → {intent}"
    if ctx.get("destination"):
        summary += f" | {ctx.get('origin') + ' → ' if ctx.get('origin') else ''}{ctx['destination']}"
    return {
        "intent": intent,
        "trip_context": ctx,
        "agent_trace": _trace_step(state, "Supervisor", "done", summary, t0),
    }


def flight_agent_node(state: TripMateState) -> dict[str, Any]:
    """Query live AviationStack flights or flight status."""
    t0 = time.perf_counter()
    query = state.get("user_query") or ""
    ctx = state.get("trip_context") or {}
    svc = get_aviation_service()

    flight_code = _extract_flight_code(query)
    if flight_code and state.get("intent") == "flights":
        res = svc.get_flight_status(flight_code)
        flights = res.get("flights") or []
        note = res.get("note") or ""
        return {
            "flight_results": flights,
            "flight_note": note,
            "agent_trace": _trace_step(
                state, "Flight Agent", "done", f"Checked status for {flight_code} ({len(flights)} result(s))", t0
            ),
        }

    origin = ctx.get("origin")
    destination = ctx.get("destination")
    if origin and destination:
        res = svc.search_flights(
            origin=str(origin),
            destination=str(destination),
            flight_date=ctx.get("start_date"),
            limit=6,
        )
        flights = res.get("flights") or []
        note = res.get("note") or ""
        dep_code = res.get("origin_iata") or resolve_iata(origin) or origin
        arr_code = res.get("destination_iata") or resolve_iata(destination) or destination
        summary = f"Queried AviationStack {dep_code} → {arr_code}: {len(flights)} flight(s)"
        return {
            "flight_results": flights,
            "flight_note": note,
            "agent_trace": _trace_step(state, "Flight Agent", "done", summary, t0),
        }

    note = "Add an origin city or airport code (e.g., HYD, DEL, JFK) to check live AviationStack flights."
    return {
        "flight_results": list(state.get("flight_results") or []),
        "flight_note": note,
        "agent_trace": _trace_step(state, "Flight Agent", "skipped", "No origin specified for flight search", t0),
    }


def research_agent_node(state: TripMateState) -> dict[str, Any]:
    """Perform live Tavily web research for attractions, hotels, and weather/tips."""
    t0 = time.perf_counter()
    intent = state.get("intent") or "plan_trip"
    ctx = state.get("trip_context") or {}
    destination = str(ctx.get("destination") or "").strip()
    query = (state.get("user_query") or "").strip()

    tavily = get_tavily_service()
    dest_results: list[dict[str, Any]] = list(state.get("destination_research") or [])
    hotel_results: list[dict[str, Any]] = list(state.get("hotel_research") or [])
    tips_results: list[dict[str, Any]] = list(state.get("weather_tips_research") or [])
    all_sources = list(state.get("sources") or [])

    if not destination:
        if query:
            res = tavily.search(query, max_results=4)
            dest_results = res.get("results") or []
            all_sources.extend(dest_results)
        return {
            "destination_research": dest_results,
            "sources": _dedupe_sources(all_sources),
            "agent_trace": _trace_step(
                state, "Research Agent", "done", f"Tavily general search ({len(dest_results)} sources)", t0
            ),
        }

    calls = 0
    if intent in ("plan_trip", "local_tips"):
        d_res = tavily.search_destination(destination, ctx.get("interests"))
        dest_results = d_res.get("results") or []
        all_sources.extend(dest_results)
        calls += 1

    if intent in ("plan_trip", "hotels"):
        h_res = tavily.search_hotels(destination, str(ctx.get("budget_level") or "moderate"))
        hotel_results = h_res.get("results") or []
        all_sources.extend(hotel_results)
        calls += 1

    if intent in ("plan_trip", "local_tips"):
        w_res = tavily.search_weather_tips(destination, ctx.get("start_date"))
        tips_results = w_res.get("results") or []
        all_sources.extend(tips_results)
        calls += 1

    deduped = _dedupe_sources(all_sources)
    summary = f"Tavily researched {destination} ({calls} queries, {len(deduped)} sources)"
    return {
        "destination_research": dest_results,
        "hotel_research": hotel_results,
        "weather_tips_research": tips_results,
        "sources": deduped,
        "agent_trace": _trace_step(state, "Research Agent", "done", summary, t0),
    }


def _build_research_context(
    dest: list[dict[str, Any]],
    hotels: list[dict[str, Any]],
    tips: list[dict[str, Any]],
) -> str:
    sections: list[str] = []
    if dest:
        lines = [f"- {r.get('title')}: {r.get('content', '')[:260]}" for r in dest[:5]]
        sections.append("DESTINATION RESEARCH:\n" + "\n".join(lines))
    if hotels:
        lines = [f"- {r.get('title')}: {r.get('content', '')[:240]}" for r in hotels[:4]]
        sections.append("HOTEL RESEARCH:\n" + "\n".join(lines))
    if tips:
        lines = [f"- {r.get('title')}: {r.get('content', '')[:220]}" for r in tips[:3]]
        sections.append("WEATHER & TIPS RESEARCH:\n" + "\n".join(lines))
    return "\n\n".join(sections) if sections else "No external web snippets available."


def _fallback_itinerary(ctx: dict[str, Any]) -> dict[str, Any]:
    dest = str(ctx.get("destination") or "Your Destination")
    days = int(ctx.get("duration_days") or 3)
    themes = [
        ("Arrival & Local Neighborhood Walk", "City Center"),
        ("Signature Landmarks & Culture", "Historic District"),
        ("Food Markets & Scenic Sunset", "Old Town & Waterfront"),
        ("Hidden Gems & Day Excursion", "Surrounding Region"),
        ("Art, Shopping & Farewell Dinner", "Creative Quarter"),
    ]
    day_list = []
    for i in range(1, days + 1):
        theme, area = themes[(i - 1) % len(themes)]
        day_list.append(
            {
                "day": i,
                "theme": theme,
                "neighborhood": area,
                "activities": [
                    {
                        "time": "Morning",
                        "title": f"Explore {dest} highlights",
                        "description": f"Start early to beat the crowds around {area} and enjoy coffee at a local cafe.",
                        "estimated_cost": "Included / Free–$",
                    },
                    {
                        "time": "Afternoon",
                        "title": "Cultural stop & local lunch",
                        "description": "Visit a signature museum, market, or park followed by regional specialties.",
                        "estimated_cost": "$$",
                    },
                    {
                        "time": "Evening",
                        "title": "Sunset viewpoint & dinner",
                        "description": "Unwind with a scenic stroll and dinner in a lively neighborhood.",
                        "estimated_cost": "$$",
                    },
                ],
                "tips": "Book popular tickets ahead of time and keep comfortable walking shoes handy.",
            }
        )
    return {
        "title": f"{days}-Day {dest} Escape",
        "overview": f"A balanced {days}-day itinerary for {dest} tailored for {ctx.get('travelers', 1)} traveler(s) at a {ctx.get('budget_level', 'moderate')} pace.",
        "days": day_list,
    }


def itinerary_agent_node(state: TripMateState) -> dict[str, Any]:
    """Generate or refine a structured day-by-day itinerary, hotel list, and tips via Groq."""
    t0 = time.perf_counter()
    ctx = state.get("trip_context") or {}
    intent = state.get("intent") or "plan_trip"
    destination = str(ctx.get("destination") or "").strip()
    days = int(ctx.get("duration_days") or 3)
    existing = state.get("existing_itinerary")

    if not destination and not existing:
        return {
            "agent_trace": _trace_step(
                state, "Itinerary Agent", "skipped", "Waiting for a destination to build itinerary", t0
            ),
        }

    research_blob = _build_research_context(
        state.get("destination_research") or [],
        state.get("hotel_research") or [],
        state.get("weather_tips_research") or [],
    )
    flight_note = state.get("flight_note") or ""
    flights = state.get("flight_results") or []
    flight_summary = (
        "\n".join(
            f"- {f.get('airline')} {f.get('flight_iata')}: "
            f"{(f.get('departure') or {}).get('iata')} → {(f.get('arrival') or {}).get('iata')} "
            f"({(f.get('departure') or {}).get('scheduled_display')})"
            for f in flights[:4]
        )
        or flight_note
    )

    parsed: Optional[dict[str, Any]] = None
    if is_groq_available():
        try:
            llm = get_llm(temperature=0.35, max_tokens=2800)
            sys_prompt = (
                "You are the TripMate AI Itinerary Architect. Create practical, geographically logical, "
                "real-world day-by-day travel itineraries grounded in the provided web research.\n"
                "Return STRICT JSON ONLY (no markdown prose outside the JSON) matching this schema:\n"
                "{\n"
                '  "title": "Catchy trip title",\n'
                '  "overview": "2-3 sentence summary of the trip vibe & pacing",\n'
                '  "days": [\n'
                "    {\n"
                '      "day": 1,\n'
                '      "theme": "Concise day theme",\n'
                '      "neighborhood": "Primary area focus",\n'
                '      "activities": [\n'
                '        {"time": "Morning (09:00)", "title": "Specific real place", "description": "Practical detail", "estimated_cost": "e.g. $15 or Free"},\n'
                '        {"time": "Lunch (13:00)", "title": "Real restaurant/food area", "description": "What to try", "estimated_cost": "$20"},\n'
                '        {"time": "Afternoon (15:00)", "title": "...", "description": "...", "estimated_cost": "..."},\n'
                '        {"time": "Evening (19:00)", "title": "...", "description": "...", "estimated_cost": "..."}\n'
                "      ],\n"
                '      "tips": "One short transit or booking tip"\n'
                "    }\n"
                "  ],\n"
                '  "hotels": [\n'
                '    {"name": "Real hotel name", "area": "Neighborhood", "tier": "budget|moderate|luxury", "price_range": "$X-$Y/night", "why": "One crisp reason"}\n'
                "  ],\n"
                '  "tips": ["Actionable tip 1", "Actionable tip 2", "Actionable tip 3", "Actionable tip 4"]\n'
                "}\n"
                f"Generate exactly {days} day(s) unless the user asked to change duration. "
                "Include 3 hotel recommendations and 4-5 practical local tips."
            )
            action = "Refine the existing itinerary according to the user's request." if intent == "refine_itinerary" and existing else "Build a fresh complete itinerary."
            user_prompt = (
                f"TASK: {action}\n"
                f"USER REQUEST: {state.get('user_query')}\n"
                f"TRIP CONTEXT: {json.dumps(ctx)}\n"
                f"EXISTING ITINERARY: {json.dumps(existing) if existing else 'None'}\n"
                f"LIVE FLIGHT INFO:\n{flight_summary or 'None'}\n\n"
                f"{research_blob}"
            )
            resp = llm.invoke([SystemMessage(content=sys_prompt), HumanMessage(content=user_prompt)])
            parsed = extract_json_block(str(resp.content))
        except Exception as exc:
            logger.warning("Itinerary LLM generation failed: %s", exc)

    if parsed and isinstance(parsed.get("days"), list) and parsed["days"]:
        structured = {
            "title": parsed.get("title") or f"{days}-Day {destination} Trip",
            "overview": parsed.get("overview") or "",
            "days": parsed["days"],
        }
        hotels = parsed.get("hotels") if isinstance(parsed.get("hotels"), list) else list(state.get("recommended_hotels") or [])
        tips = parsed.get("tips") if isinstance(parsed.get("tips"), list) else list(state.get("travel_tips") or [])
        action_label = "Refined" if intent == "refine_itinerary" else "Crafted"
        summary = f"{action_label} {len(structured['days'])}-day itinerary & {len(hotels)} stay picks"
    else:
        structured = existing if (intent == "refine_itinerary" and existing) else _fallback_itinerary(ctx)
        hotels = list(state.get("recommended_hotels") or [])
        tips = list(state.get("travel_tips") or [
            f"Double-check visa and entry requirements for {destination}.",
            "Reserve popular attractions and trains a few weeks ahead.",
            "Keep a digital and offline map of your neighborhood.",
        ])
        summary = f"Built baseline {len(structured.get('days', []))}-day itinerary (structured fallback)"

    return {
        "structured_itinerary": structured,
        "recommended_hotels": hotels,
        "travel_tips": [str(t) for t in tips[:8]],
        "agent_trace": _trace_step(state, "Itinerary Agent", "done", summary, t0),
    }


def budget_agent_node(state: TripMateState) -> dict[str, Any]:
    """Calculate realistic itemized budget aligned with target budget & currency."""
    t0 = time.perf_counter()
    ctx = state.get("trip_context") or {}
    destination = str(ctx.get("destination") or "your destination")
    breakdown = estimate_budget_breakdown(
        destination=destination,
        duration_days=int(ctx.get("duration_days") or 3),
        travelers=int(ctx.get("travelers") or 1),
        budget_level=str(ctx.get("budget_level") or "moderate"),
        total_budget=ctx.get("total_budget"),
        currency=str(ctx.get("currency") or "USD"),
    )
    total_fmt = format_currency(breakdown["total_estimated"], breakdown["currency"])
    summary = f"Estimated total {total_fmt} ({breakdown['currency']}) across 6 categories"
    return {
        "budget_breakdown": breakdown,
        "agent_trace": _trace_step(state, "Budget Agent", "done", summary, t0),
    }


def responder_node(state: TripMateState) -> dict[str, Any]:
    """Synthesize a crisp, helpful Markdown response referencing structured outputs and sources."""
    t0 = time.perf_counter()
    intent = state.get("intent") or "chat"
    query = (state.get("user_query") or "").strip()
    ctx = state.get("trip_context") or {}
    itinerary = state.get("structured_itinerary")
    hotels = state.get("recommended_hotels") or []
    flights = state.get("flight_results") or []
    flight_note = state.get("flight_note") or ""
    budget = state.get("budget_breakdown")
    tips = state.get("travel_tips") or []
    sources = state.get("sources") or []
    research_blob = _build_research_context(
        state.get("destination_research") or [],
        state.get("hotel_research") or [],
        state.get("weather_tips_research") or [],
    )

    reply_text = ""
    if is_groq_available():
        try:
            llm = get_llm(temperature=0.45, max_tokens=1400)
            sys_prompt = (
                "You are TripMate AI, a warm, sharp, practical travel concierge. "
                "Write concise, well-structured Markdown (headings, bullet points, bold key places). "
                "If a structured itinerary, budget breakdown, or live flight cards were generated, "
                "summarize the highlights and let the user know the full interactive view is ready in the Trip Canvas on the right. "
                "Never invent fake live flight numbers, prices, or booking confirmation codes; clearly distinguish live AviationStack data from general estimates."
            )
            history_msgs = list(state.get("messages") or [])[-6:]
            context_summary = (
                f"INTENT: {intent}\n"
                f"TRIP CONTEXT: {json.dumps(ctx)}\n"
                f"ITINERARY READY: {bool(itinerary)} ({itinerary.get('title') if itinerary else ''}, {len((itinerary or {}).get('days', []))} days)\n"
                f"ITINERARY OVERVIEW: {(itinerary or {}).get('overview', '')}\n"
                f"HOTEL PICKS: {json.dumps(hotels[:3]) if hotels else 'None'}\n"
                f"FLIGHT NOTE: {flight_note}\n"
                f"LIVE FLIGHTS: {json.dumps(flights[:5]) if flights else 'None'}\n"
                f"BUDGET SUMMARY: {json.dumps(budget) if budget else 'None'}\n"
                f"KEY TIPS: {json.dumps(tips[:5]) if tips else 'None'}\n"
                f"RESEARCH:\n{research_blob[:1800]}\n"
                f"SOURCES COUNT: {len(sources)}"
            )
            msgs: list[Any] = [
                SystemMessage(content=sys_prompt),
                SystemMessage(content=f"GROUNDED DATA FOR THIS TURN:\n{context_summary}"),
            ]
            # Append recent conversational context excluding duplicate latest message
            for m in history_msgs[:-1]:
                if isinstance(m, (HumanMessage, AIMessage)):
                    msgs.append(m)
            msgs.append(HumanMessage(content=query or "Summarize my trip plan."))

            resp = llm.invoke(msgs)
            reply_text = str(resp.content).strip()
        except Exception as exc:
            logger.warning("Responder LLM failed: %s", exc)

    if not reply_text:
        parts: list[str] = []
        if itinerary:
            parts.append(f"### {itinerary.get('title', 'Your Trip Plan')}")
            if itinerary.get("overview"):
                parts.append(itinerary["overview"])
            parts.append(f"I've built a **{len(itinerary.get('days', []))}-day itinerary** — open the **Itinerary** tab in the Trip Canvas to explore every activity, stay, and tip.")
        if flights:
            parts.append(f"### Live Flight Results\n{flight_note}")
            for f in flights[:5]:
                dep = f.get("departure") or {}
                arr = f.get("arrival") or {}
                parts.append(
                    f"- **{f.get('airline')} {f.get('flight_iata')}** — {dep.get('iata')} → {arr.get('iata')} "
                    f"({dep.get('scheduled_display')} → {arr.get('scheduled_display')}) · `{f.get('status')}`"
                )
        elif flight_note and intent == "flights":
            parts.append(flight_note)
        if budget:
            cur = budget["currency"]
            parts.append(
                f"### Budget Snapshot\nEstimated total: **{format_currency(budget['total_estimated'], cur)}** "
                f"({format_currency(budget['per_person'], cur)} / person). See the **Budget** tab for the visual breakdown."
            )
        if not parts:
            parts.append(
                "I'm ready to plan your trip! Tell me where you'd like to go, how many days, your travel dates, "
                "budget level, or ask me to check live flights (e.g., *'Plan 4 days in Kyoto from HYD on a moderate budget'*)."
            )
        reply_text = "\n\n".join(parts)

    return {
        "final_response": reply_text,
        "messages": [AIMessage(content=reply_text)],
        "agent_trace": _trace_step(state, "Responder", "done", "Synthesized grounded reply", t0),
    }
