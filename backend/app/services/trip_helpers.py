"""Domain utilities for TripMate AI: airports, JSON parsing, budgets, packing, export."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any, Optional

# Curated major global & Indian airports for instant IATA resolution & autocomplete.
AIRPORTS: list[dict[str, str]] = [
    {"iata": "HYD", "city": "Hyderabad", "country": "India", "name": "Rajiv Gandhi International"},
    {"iata": "DEL", "city": "New Delhi", "country": "India", "name": "Indira Gandhi International"},
    {"iata": "BOM", "city": "Mumbai", "country": "India", "name": "Chhatrapati Shivaji Maharaj"},
    {"iata": "BLR", "city": "Bengaluru", "country": "India", "name": "Kempegowda International"},
    {"iata": "MAA", "city": "Chennai", "country": "India", "name": "Chennai International"},
    {"iata": "CCU", "city": "Kolkata", "country": "India", "name": "Netaji Subhas Chandra Bose"},
    {"iata": "GOI", "city": "Goa", "country": "India", "name": "Dabolim Airport"},
    {"iata": "GOX", "city": "North Goa", "country": "India", "name": "Manohar International (Mopa)"},
    {"iata": "COK", "city": "Kochi", "country": "India", "name": "Cochin International"},
    {"iata": "JAI", "city": "Jaipur", "country": "India", "name": "Jaipur International"},
    {"iata": "AMD", "city": "Ahmedabad", "country": "India", "name": "Sardar Vallabhbhai Patel"},
    {"iata": "PNQ", "city": "Pune", "country": "India", "name": "Pune Airport"},
    {"iata": "VNS", "city": "Varanasi", "country": "India", "name": "Lal Bahadur Shastri"},
    {"iata": "UDR", "city": "Udaipur", "country": "India", "name": "Maharana Pratap Airport"},
    {"iata": "SXR", "city": "Srinagar", "country": "India", "name": "Sheikh ul-Alam International"},
    {"iata": "IXC", "city": "Chandigarh", "country": "India", "name": "Shaheed Bhagat Singh"},
    {"iata": "TRV", "city": "Thiruvananthapuram", "country": "India", "name": "Trivandrum International"},
    {"iata": "DXB", "city": "Dubai", "country": "UAE", "name": "Dubai International"},
    {"iata": "AUH", "city": "Abu Dhabi", "country": "UAE", "name": "Zayed International"},
    {"iata": "DOH", "city": "Doha", "country": "Qatar", "name": "Hamad International"},
    {"iata": "SIN", "city": "Singapore", "country": "Singapore", "name": "Singapore Changi"},
    {"iata": "BKK", "city": "Bangkok", "country": "Thailand", "name": "Suvarnabhumi Airport"},
    {"iata": "HKT", "city": "Phuket", "country": "Thailand", "name": "Phuket International"},
    {"iata": "KUL", "city": "Kuala Lumpur", "country": "Malaysia", "name": "KLIA"},
    {"iata": "DPS", "city": "Bali", "country": "Indonesia", "name": "Ngurah Rai International"},
    {"iata": "MLE", "city": "Malé", "country": "Maldives", "name": "Velana International"},
    {"iata": "CMB", "city": "Colombo", "country": "Sri Lanka", "name": "Bandaranaike International"},
    {"iata": "KTM", "city": "Kathmandu", "country": "Nepal", "name": "Tribhuvan International"},
    {"iata": "NRT", "city": "Tokyo", "country": "Japan", "name": "Narita International"},
    {"iata": "HND", "city": "Tokyo Haneda", "country": "Japan", "name": "Haneda Airport"},
    {"iata": "KIX", "city": "Osaka", "country": "Japan", "name": "Kansai International"},
    {"iata": "ICN", "city": "Seoul", "country": "South Korea", "name": "Incheon International"},
    {"iata": "HKG", "city": "Hong Kong", "country": "Hong Kong", "name": "Hong Kong International"},
    {"iata": "SGN", "city": "Ho Chi Minh City", "country": "Vietnam", "name": "Tan Son Nhat"},
    {"iata": "HAN", "city": "Hanoi", "country": "Vietnam", "name": "Noi Bai International"},
    {"iata": "LHR", "city": "London", "country": "UK", "name": "Heathrow Airport"},
    {"iata": "LGW", "city": "London Gatwick", "country": "UK", "name": "Gatwick Airport"},
    {"iata": "CDG", "city": "Paris", "country": "France", "name": "Charles de Gaulle"},
    {"iata": "FCO", "city": "Rome", "country": "Italy", "name": "Leonardo da Vinci–Fiumicino"},
    {"iata": "MXP", "city": "Milan", "country": "Italy", "name": "Milan Malpensa"},
    {"iata": "VCE", "city": "Venice", "country": "Italy", "name": "Venice Marco Polo"},
    {"iata": "AMS", "city": "Amsterdam", "country": "Netherlands", "name": "Amsterdam Schiphol"},
    {"iata": "FRA", "city": "Frankfurt", "country": "Germany", "name": "Frankfurt Airport"},
    {"iata": "MUC", "city": "Munich", "country": "Germany", "name": "Munich Airport"},
    {"iata": "ZRH", "city": "Zurich", "country": "Switzerland", "name": "Zurich Airport"},
    {"iata": "BCN", "city": "Barcelona", "country": "Spain", "name": "Barcelona-El Prat"},
    {"iata": "MAD", "city": "Madrid", "country": "Spain", "name": "Adolfo Suárez Madrid–Barajas"},
    {"iata": "LIS", "city": "Lisbon", "country": "Portugal", "name": "Humberto Delgado"},
    {"iata": "ATH", "city": "Athens", "country": "Greece", "name": "Athens International"},
    {"iata": "IST", "city": "Istanbul", "country": "Turkey", "name": "Istanbul Airport"},
    {"iata": "JFK", "city": "New York", "country": "USA", "name": "John F. Kennedy International"},
    {"iata": "EWR", "city": "Newark", "country": "USA", "name": "Newark Liberty International"},
    {"iata": "LAX", "city": "Los Angeles", "country": "USA", "name": "Los Angeles International"},
    {"iata": "SFO", "city": "San Francisco", "country": "USA", "name": "San Francisco International"},
    {"iata": "ORD", "city": "Chicago", "country": "USA", "name": "O'Hare International"},
    {"iata": "MIA", "city": "Miami", "country": "USA", "name": "Miami International"},
    {"iata": "SEA", "city": "Seattle", "country": "USA", "name": "Seattle-Tacoma International"},
    {"iata": "BOS", "city": "Boston", "country": "USA", "name": "Logan International"},
    {"iata": "LAS", "city": "Las Vegas", "country": "USA", "name": "Harry Reid International"},
    {"iata": "YYZ", "city": "Toronto", "country": "Canada", "name": "Toronto Pearson"},
    {"iata": "YVR", "city": "Vancouver", "country": "Canada", "name": "Vancouver International"},
    {"iata": "SYD", "city": "Sydney", "country": "Australia", "name": "Sydney Kingsford Smith"},
    {"iata": "MEL", "city": "Melbourne", "country": "Australia", "name": "Melbourne Airport"},
    {"iata": "AKL", "city": "Auckland", "country": "New Zealand", "name": "Auckland Airport"},
    {"iata": "CAI", "city": "Cairo", "country": "Egypt", "name": "Cairo International"},
    {"iata": "CPT", "city": "Cape Town", "country": "South Africa", "name": "Cape Town International"},
]

_CITY_ALIASES: dict[str, str] = {
    "delhi": "DEL",
    "new delhi": "DEL",
    "bombay": "BOM",
    "mumbai": "BOM",
    "bangalore": "BLR",
    "bengaluru": "BLR",
    "madras": "MAA",
    "chennai": "MAA",
    "calcutta": "CCU",
    "kolkata": "CCU",
    "hyd": "HYD",
    "hyderabad": "HYD",
    "goa": "GOI",
    "panaji": "GOI",
    "cochin": "COK",
    "kochi": "COK",
    "kyoto": "KIX",
    "osaka": "KIX",
    "tokyo": "HND",
    "nyc": "JFK",
    "new york city": "JFK",
    "manhattan": "JFK",
    "sf": "SFO",
    "la": "LAX",
    "bali": "DPS",
    "ubud": "DPS",
    "maldives": "MLE",
    "male": "MLE",
    "santorini": "ATH",
    "dubai": "DXB",
    "london": "LHR",
    "paris": "CDG",
    "rome": "FCO",
    "singapore": "SIN",
    "bangkok": "BKK",
    "phuket": "HKT",
    "seoul": "ICN",
    "swiss": "ZRH",
    "switzerland": "ZRH",
}

CURRENCY_SYMBOLS: dict[str, str] = {
    "USD": "$",
    "INR": "₹",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "AED": "AED ",
    "SGD": "S$",
    "THB": "฿",
    "AUD": "A$",
    "CAD": "C$",
}

# Approximate exchange rate vs USD for realistic budget estimates.
APPROX_USD_RATE: dict[str, float] = {
    "USD": 1.0,
    "INR": 84.0,
    "EUR": 0.92,
    "GBP": 0.79,
    "JPY": 152.0,
    "AED": 3.67,
    "SGD": 1.34,
    "THB": 34.5,
    "AUD": 1.54,
    "CAD": 1.40,
}


def resolve_iata(query: Optional[str]) -> Optional[str]:
    """Resolve a city name, alias, or 3-letter IATA code to uppercase IATA."""
    if not query:
        return None
    cleaned = query.strip()
    if not cleaned:
        return None
    # Exact 3-letter code
    if re.fullmatch(r"[A-Za-z]{3}", cleaned):
        return cleaned.upper()
    # Parenthesized code e.g. "Hyderabad (HYD)"
    paren = re.search(r"\(([A-Za-z]{3})\)", cleaned)
    if paren:
        return paren.group(1).upper()

    low = cleaned.lower()
    if low in _CITY_ALIASES:
        return _CITY_ALIASES[low]
    for ap in AIRPORTS:
        if low == ap["city"].lower() or low in ap["city"].lower() or ap["city"].lower() in low:
            return ap["iata"]
    for alias, code in _CITY_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", low):
            return code
    return None


def search_airports(query: str, limit: int = 8) -> list[dict[str, str]]:
    """Autocomplete search over curated airports."""
    q = (query or "").strip().lower()
    if not q:
        return AIRPORTS[:limit]
    scored: list[tuple[int, dict[str, str]]] = []
    for ap in AIRPORTS:
        iata = ap["iata"].lower()
        city = ap["city"].lower()
        country = ap["country"].lower()
        name = ap["name"].lower()
        if iata == q:
            scored.append((0, ap))
        elif iata.startswith(q) or city.startswith(q):
            scored.append((1, ap))
        elif q in city or q in country or q in name:
            scored.append((2, ap))
    scored.sort(key=lambda pair: (pair[0], pair[1]["city"]))
    return [item for _, item in scored[:limit]]


def format_currency(amount: float, currency: str = "USD") -> str:
    cur = (currency or "USD").upper()
    sym = CURRENCY_SYMBOLS.get(cur, f"{cur} ")
    if cur in ("JPY", "INR", "THB"):
        return f"{sym}{amount:,.0f}"
    return f"{sym}{amount:,.2f}"


def calculate_duration_days(
    start_date: Optional[str], end_date: Optional[str], default: int = 3
) -> int:
    """Compute inclusive trip duration in days from ISO date strings."""
    if not start_date or not end_date:
        return max(1, min(30, default))
    try:
        s = date.fromisoformat(start_date[:10])
        e = date.fromisoformat(end_date[:10])
        diff = (e - s).days + 1
        if 1 <= diff <= 30:
            return diff
    except ValueError:
        pass
    return max(1, min(30, default))


def extract_json_block(text: str) -> Optional[dict[str, Any]]:
    """Safely extract a JSON object from an LLM response (handles code fences)."""
    if not text:
        return None
    cleaned = text.strip()
    # Try direct parse first
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Try fenced ```json ... ``` blocks
    fences = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    for block in fences:
        try:
            parsed = json.loads(block)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue

    # Fallback: outermost {...}
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return None


def estimate_budget_breakdown(
    destination: str,
    duration_days: int = 3,
    travelers: int = 1,
    budget_level: str = "moderate",
    total_budget: Optional[float] = None,
    currency: str = "USD",
) -> dict[str, Any]:
    """Generate a realistic itemized budget breakdown in the requested currency."""
    days = max(1, int(duration_days or 3))
    pax = max(1, int(travelers or 1))
    cur = (currency or "USD").upper()
    rate = APPROX_USD_RATE.get(cur, 1.0)
    level = (budget_level or "moderate").lower()

    if total_budget and total_budget > 0:
        target = float(total_budget)
        weights = {
            "flights": 0.30,
            "accommodation": 0.32,
            "food": 0.17,
            "activities": 0.11,
            "transport": 0.05,
            "buffer": 0.05,
        }
        categories = [
            {"key": "flights", "label": "Flights", "amount": round(target * weights["flights"], 2)},
            {
                "key": "accommodation",
                "label": "Accommodation",
                "amount": round(target * weights["accommodation"], 2),
            },
            {"key": "food", "label": "Food & Dining", "amount": round(target * weights["food"], 2)},
            {
                "key": "activities",
                "label": "Activities & Entry",
                "amount": round(target * weights["activities"], 2),
            },
            {
                "key": "transport",
                "label": "Local Transport",
                "amount": round(target * weights["transport"], 2),
            },
            {"key": "buffer", "label": "Misc & Buffer", "amount": round(target * weights["buffer"], 2)},
        ]
        estimated_total = round(sum(c["amount"] for c in categories), 2)
        return {
            "currency": cur,
            "total_estimated": estimated_total,
            "target_budget": round(target, 2),
            "per_person": round(estimated_total / pax, 2),
            "per_day": round(estimated_total / days, 2),
            "status": "on_track",
            "variance": round(target - estimated_total, 2),
            "categories": categories,
            "notes": [
                f"Allocated for {pax} traveler(s) over {days} day(s) in {destination}.",
                "Includes a 5% contingency buffer for tips, taxes, and spontaneous stops.",
            ],
        }

    # Heuristic daily per-person baselines in USD
    daily_usd = {
        "budget": {"hotel": 55, "food": 28, "activities": 20, "transport": 12},
        "moderate": {"hotel": 135, "food": 60, "activities": 45, "transport": 25},
        "luxury": {"hotel": 340, "food": 140, "activities": 110, "transport": 65},
    }.get(level, {"hotel": 135, "food": 60, "activities": 45, "transport": 25})

    nights = max(1, days - 1) if days > 1 else 1
    rooms = max(1, (pax + 1) // 2)
    flight_per_pax_usd = {"budget": 260, "moderate": 420, "luxury": 980}.get(level, 420)

    raw_usd = {
        "flights": flight_per_pax_usd * pax,
        "accommodation": daily_usd["hotel"] * nights * rooms,
        "food": daily_usd["food"] * days * pax,
        "activities": daily_usd["activities"] * days * pax,
        "transport": daily_usd["transport"] * days * pax,
    }
    subtotal = sum(raw_usd.values())
    raw_usd["buffer"] = round(subtotal * 0.08, 2)

    categories = [
        {"key": "flights", "label": "Flights", "amount": round(raw_usd["flights"] * rate, 2)},
        {
            "key": "accommodation",
            "label": "Accommodation",
            "amount": round(raw_usd["accommodation"] * rate, 2),
        },
        {"key": "food", "label": "Food & Dining", "amount": round(raw_usd["food"] * rate, 2)},
        {
            "key": "activities",
            "label": "Activities & Entry",
            "amount": round(raw_usd["activities"] * rate, 2),
        },
        {
            "key": "transport",
            "label": "Local Transport",
            "amount": round(raw_usd["transport"] * rate, 2),
        },
        {"key": "buffer", "label": "Misc & Buffer", "amount": round(raw_usd["buffer"] * rate, 2)},
    ]
    estimated_total = round(sum(c["amount"] for c in categories), 2)
    return {
        "currency": cur,
        "total_estimated": estimated_total,
        "target_budget": None,
        "per_person": round(estimated_total / pax, 2),
        "per_day": round(estimated_total / days, 2),
        "status": "estimated",
        "variance": 0.0,
        "categories": categories,
        "notes": [
            f"Estimated {level}-tier budget for {pax} traveler(s), {days} day(s) in {destination}.",
            "Actual flight and hotel prices vary by season and booking window.",
        ],
    }


def generate_smart_packing_list(
    destination: str,
    duration_days: int = 3,
    interests: Optional[list[str]] = None,
    budget_level: str = "moderate",
) -> list[dict[str, str]]:
    """Build a practical categorized packing checklist tailored to trip details."""
    days = max(1, int(duration_days or 3))
    tops = min(10, days + 1)
    bottoms = max(2, min(6, (days + 1) // 2 + 1))
    interests_low = " ".join(i.lower() for i in (interests or []))
    dest_low = (destination or "").lower()

    items: list[dict[str, str]] = [
        {"category": "Documents", "item": "Passport / Government photo ID"},
        {"category": "Documents", "item": "Flight tickets & boarding passes (digital + backup)"},
        {"category": "Documents", "item": "Hotel booking confirmations & itinerary copy"},
        {"category": "Documents", "item": "Travel insurance details & emergency contacts"},
        {"category": "Documents", "item": "Credit/debit cards & small local currency cash"},
        {"category": "Clothing", "item": f"{tops} tops / t-shirts (breathable layers)"},
        {"category": "Clothing", "item": f"{bottoms} pairs of comfortable pants / shorts"},
        {"category": "Clothing", "item": f"{tops} sets of undergarments & socks"},
        {"category": "Clothing", "item": "Comfortable broken-in walking shoes"},
        {"category": "Clothing", "item": "Sleepwear & light jacket / cardigan"},
        {"category": "Electronics", "item": "Smartphone & charging cable"},
        {"category": "Electronics", "item": "Portable power bank (10,000–20,000 mAh)"},
        {"category": "Electronics", "item": "Universal travel power adapter"},
        {"category": "Electronics", "item": "Earphones / noise-cancelling headphones"},
        {"category": "Toiletries", "item": "Toothbrush, toothpaste & travel-size wash"},
        {"category": "Toiletries", "item": "Sunscreen (SPF 30+) & lip balm"},
        {"category": "Toiletries", "item": "Personal medications & mini first-aid kit"},
        {"category": "Toiletries", "item": "Hand sanitizer & wet wipes"},
        {"category": "Daypack", "item": "Reusable water bottle"},
        {"category": "Daypack", "item": "Compact foldable daypack / tote"},
        {"category": "Daypack", "item": "Sunglasses & travel umbrella"},
    ]

    if any(k in dest_low + " " + interests_low for k in ("beach", "goa", "bali", "phuket", "maldives", "island", "coast")):
        items.extend(
            [
                {"category": "Destination Gear", "item": "Swimwear & quick-dry beach towel"},
                {"category": "Destination Gear", "item": "Flip-flops / water sandals"},
                {"category": "Destination Gear", "item": "Wide-brim hat & after-sun aloe gel"},
            ]
        )
    if any(k in dest_low + " " + interests_low for k in ("hike", "hiking", "mountain", "trek", "nature", "alps", "kashmir", "srinagar", "swiss")):
        items.extend(
            [
                {"category": "Destination Gear", "item": "Insulated jacket & thermal base layer"},
                {"category": "Destination Gear", "item": "Trail / hiking shoes with grip"},
                {"category": "Destination Gear", "item": "Rain shell & blister plasters"},
            ]
        )
    if any(k in interests_low for k in ("food", "nightlife", "luxury", "fine dining")) or budget_level == "luxury":
        items.append({"category": "Clothing", "item": "Smart-casual evening outfit"})
    if any(k in dest_low + " " + interests_low for k in ("temple", "culture", "heritage", "kyoto", "varanasi", "jaipur", "rome", "istanbul")):
        items.append({"category": "Clothing", "item": "Modest attire / light scarf for temple & shrine visits"})
    if any(k in interests_low for k in ("photo", "photography")):
        items.append({"category": "Electronics", "item": "Camera, extra SD cards & battery"})

    return items


def render_trip_markdown(trip: dict[str, Any]) -> str:
    """Export a trip plan into clean, shareable Markdown."""
    lines: list[str] = [
        f"# {trip.get('title') or trip.get('destination', 'TripMate Plan')}",
        "",
        f"- **Route:** {trip.get('origin') or 'TBD'} → {trip.get('destination', 'TBD')}",
        f"- **Dates:** {trip.get('start_date') or 'Flexible'} to {trip.get('end_date') or 'Flexible'} ({trip.get('duration_days', 3)} days)",
        f"- **Travelers:** {trip.get('travelers', 1)}",
        f"- **Budget Tier:** {(trip.get('budget_level') or 'moderate').title()} ({trip.get('currency', 'USD')})",
    ]
    if trip.get("total_budget"):
        lines.append(
            f"- **Target Budget:** {format_currency(float(trip['total_budget']), trip.get('currency', 'USD'))}"
        )
    if trip.get("interests"):
        lines.append(f"- **Interests:** {', '.join(trip['interests'])}")

    if trip.get("summary"):
        lines.extend(["", "## Overview", "", trip["summary"]])

    itinerary = trip.get("itinerary") or {}
    days = itinerary.get("days") or []
    if days:
        lines.extend(["", "## Day-by-Day Itinerary"])
        for day in days:
            lines.extend(["", f"### Day {day.get('day', '?')}: {day.get('theme') or 'Explore'}"])
            if day.get("neighborhood"):
                lines.append(f"*Area focus: {day['neighborhood']}*")
            lines.append("")
            for slot in day.get("activities") or []:
                time_label = slot.get("time") or ""
                title = slot.get("title") or "Activity"
                desc = slot.get("description") or ""
                cost = slot.get("estimated_cost")
                cost_str = f" (~{cost})" if cost else ""
                lines.append(f"- **{time_label}** — **{title}**{cost_str}: {desc}")
            if day.get("tips"):
                lines.append(f"- *Tip:* {day['tips']}")

    hotels = trip.get("hotels") or []
    if hotels:
        lines.extend(["", "## Recommended Stays", ""])
        for h in hotels:
            lines.append(
                f"- **{h.get('name', 'Hotel')}** ({h.get('area', 'Central')}, {h.get('price_range', '')}) — {h.get('why', '')}"
            )

    flights = trip.get("flights") or []
    if flights:
        lines.extend(["", "## Flight Options & Tracking", ""])
        for f in flights:
            dep = f.get("departure") or {}
            arr = f.get("arrival") or {}
            lines.append(
                f"- **{f.get('airline', 'Airline')} {f.get('flight_iata', '')}**: "
                f"{dep.get('iata', '?')} → {arr.get('iata', '?')} "
                f"({dep.get('scheduled_display', 'TBD')} - {arr.get('scheduled_display', 'TBD')}) "
                f"[{f.get('status', 'scheduled')}]"
            )

    budget = trip.get("budget") or {}
    if budget.get("categories"):
        cur = budget.get("currency", trip.get("currency", "USD"))
        lines.extend(["", "## Budget Breakdown", ""])
        for cat in budget["categories"]:
            lines.append(f"- **{cat['label']}**: {format_currency(float(cat['amount']), cur)}")
        lines.append(
            f"- **Estimated Total**: **{format_currency(float(budget.get('total_estimated', 0)), cur)}**"
        )

    tips = trip.get("tips") or []
    if tips:
        lines.extend(["", "## Local Tips", ""])
        for tip in tips:
            lines.append(f"- {tip}")

    lines.extend(
        [
            "",
            "---",
            f"*Generated by TripMate AI on {datetime.now().strftime('%Y-%m-%d %H:%M')}*",
            "",
        ]
    )
    return "\n".join(lines)
