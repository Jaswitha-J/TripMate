"""Unit tests for TripMate AI domain helpers."""

from __future__ import annotations

import unittest

from backend.app.services.trip_helpers import (
    calculate_duration_days,
    estimate_budget_breakdown,
    extract_json_block,
    format_currency,
    generate_smart_packing_list,
    render_trip_markdown,
    resolve_iata,
    search_airports,
)


class TestTripHelpers(unittest.TestCase):
    def test_resolve_iata_codes_and_cities(self) -> None:
        self.assertEqual(resolve_iata("HYD"), "HYD")
        self.assertEqual(resolve_iata("hyd"), "HYD")
        self.assertEqual(resolve_iata("Hyderabad"), "HYD")
        self.assertEqual(resolve_iata("Hyderabad (HYD)"), "HYD")
        self.assertEqual(resolve_iata("Bengaluru"), "BLR")
        self.assertEqual(resolve_iata("Bangalore"), "BLR")
        self.assertEqual(resolve_iata("Kyoto"), "KIX")
        self.assertEqual(resolve_iata("New York"), "JFK")
        self.assertIsNone(resolve_iata(""))
        self.assertIsNone(resolve_iata("AtlantisUnknownCity"))

    def test_search_airports(self) -> None:
        hits = search_airports("del")
        self.assertTrue(any(a["iata"] == "DEL" for a in hits))
        all_hits = search_airports("", limit=5)
        self.assertEqual(len(all_hits), 5)

    def test_calculate_duration_days(self) -> None:
        self.assertEqual(calculate_duration_days("2026-05-01", "2026-05-05"), 5)
        self.assertEqual(calculate_duration_days("2026-05-01", "2026-05-01"), 1)
        self.assertEqual(calculate_duration_days(None, "2026-05-05", default=4), 4)
        self.assertEqual(calculate_duration_days("bad-date", "2026-05-05", default=3), 3)

    def test_extract_json_block(self) -> None:
        raw = 'Sure! Here is your plan:\n```json\n{"intent": "plan_trip", "destination": "Goa"}\n```\nEnjoy!'
        parsed = extract_json_block(raw)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["intent"], "plan_trip")
        self.assertEqual(parsed["destination"], "Goa")

        self.assertEqual(extract_json_block('{"a": 1}'), {"a": 1})
        self.assertIsNone(extract_json_block("not json at all"))

    def test_estimate_budget_with_target(self) -> None:
        b = estimate_budget_breakdown(
            destination="Goa",
            duration_days=4,
            travelers=2,
            budget_level="moderate",
            total_budget=50000,
            currency="INR",
        )
        self.assertEqual(b["currency"], "INR")
        self.assertEqual(len(b["categories"]), 6)
        self.assertAlmostEqual(b["total_estimated"], 50000, delta=1.0)
        self.assertAlmostEqual(b["per_person"], 25000, delta=1.0)
        self.assertEqual(b["status"], "on_track")

    def test_estimate_budget_without_target(self) -> None:
        budget_low = estimate_budget_breakdown("Kyoto", 5, 2, "budget", None, "USD")
        budget_lux = estimate_budget_breakdown("Kyoto", 5, 2, "luxury", None, "USD")
        self.assertGreater(budget_lux["total_estimated"], budget_low["total_estimated"])
        self.assertEqual(budget_low["status"], "estimated")

    def test_format_currency(self) -> None:
        self.assertEqual(format_currency(1250.5, "USD"), "$1,250.50")
        self.assertEqual(format_currency(50000, "INR"), "₹50,000")

    def test_generate_smart_packing_list(self) -> None:
        beach = generate_smart_packing_list("Goa", 4, ["beaches", "food"], "moderate")
        self.assertTrue(any("Swimwear" in i["item"] for i in beach))
        temple = generate_smart_packing_list("Kyoto", 5, ["temples", "photography"], "moderate")
        self.assertTrue(any("Camera" in i["item"] for i in temple))
        self.assertTrue(any("scarf" in i["item"].lower() for i in temple))

    def test_render_trip_markdown(self) -> None:
        md = render_trip_markdown(
            {
                "title": "4-Day Goa Escape",
                "origin": "HYD",
                "destination": "Goa",
                "duration_days": 4,
                "travelers": 2,
                "budget_level": "moderate",
                "currency": "INR",
                "summary": "Sun, heritage, and great seafood.",
                "itinerary": {
                    "days": [
                        {
                            "day": 1,
                            "theme": "North Goa Beaches",
                            "neighborhood": "Anjuna",
                            "activities": [
                                {"time": "Morning", "title": "Vagator Beach", "description": "Cliffside views"}
                            ],
                        }
                    ]
                },
                "tips": ["Rent a scooter early."],
            }
        )
        self.assertIn("# 4-Day Goa Escape", md)
        self.assertIn("Vagator Beach", md)
        self.assertIn("Rent a scooter early.", md)


if __name__ == "__main__":
    unittest.main()
