"""Unit tests for AviationStack, Tavily, and LangGraph multi-agent workflow."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from langgraph.checkpoint.memory import MemorySaver

from backend.app.agents.graph import build_graph
from backend.app.agents.nodes import _extract_flight_code, _heuristic_intent
from backend.app.services.aviation_service import AviationStackService, _normalize_flight
from backend.app.services.llm import reset_model_cache, resolve_groq_model
from backend.app.services.tavily_service import _normalize_results


class TestAviationAndTavily(unittest.TestCase):
    def test_normalize_flight(self) -> None:
        sample = {
            "flight_date": "2026-12-23",
            "flight_status": "scheduled",
            "airline": {"name": "IndiGo", "iata": "6E"},
            "flight": {"number": "204", "iata": "6E204"},
            "departure": {
                "airport": "Indira Gandhi International",
                "iata": "DEL",
                "terminal": "2",
                "gate": "14",
                "scheduled": "2026-12-23T08:00:00+00:00",
            },
            "arrival": {
                "airport": "Chhatrapati Shivaji Maharaj",
                "iata": "BOM",
                "terminal": "2",
                "scheduled": "2026-12-23T10:15:00+00:00",
            },
        }
        norm = _normalize_flight(sample)
        self.assertEqual(norm["airline"], "IndiGo")
        self.assertEqual(norm["flight_iata"], "6E204")
        self.assertEqual(norm["duration"], "2h 15m")
        self.assertEqual(norm["departure"]["iata"], "DEL")
        self.assertEqual(norm["arrival"]["iata"], "BOM")

    def test_aviation_retries_without_flight_date_on_free_tier_restriction(self) -> None:
        svc = AviationStackService(api_key="test-key")
        call_log = []

        def fake_req(params):
            call_log.append(dict(params))
            if "flight_date" in params:
                return [], "function_access_restricted", "Date filter restricted"
            return ([{"flight_iata": "AI101", "departure": {"iata": "DEL"}, "arrival": {"iata": "BOM"}}], None, None)

        with patch.object(svc, "_request_flights", side_effect=fake_req):
            res = svc.search_flights("Delhi", "Mumbai", flight_date="2027-01-15")

        self.assertEqual(len(call_log), 2)
        self.assertIn("flight_date", call_log[0])
        self.assertNotIn("flight_date", call_log[1])
        self.assertEqual(res["source"], "aviationstack")
        self.assertEqual(len(res["flights"]), 1)

    def test_aviation_unresolved_city(self) -> None:
        svc = AviationStackService(api_key="test-key")
        res = svc.search_flights("Unknownville", "Mumbai")
        self.assertEqual(res["source"], "resolution_needed")
        self.assertEqual(res["flights"], [])

    def test_normalize_tavily_results(self) -> None:
        raw = {
            "results": [
                {"title": "Top Kyoto Temples", "url": "https://example.com/kyoto", "content": "Kiyomizu-dera & Fushimi Inari"},
                {"title": "Empty", "url": "", "content": ""},
            ]
        }
        norm = _normalize_results(raw)
        self.assertEqual(len(norm), 2)
        self.assertEqual(norm[0]["source"], "tavily")
        self.assertEqual(norm[0]["url"], "https://example.com/kyoto")

    def test_groq_model_fallback_skips_non_chat_models(self) -> None:
        reset_model_cache()
        fake_model_ids = ["whisper-large-v3", "meta-llama/llama-prompt-guard-2-22m", "openai/gpt-oss-120b"]
        fake_client = MagicMock()
        fake_client.models.list.return_value.data = [MagicMock(id=m) for m in fake_model_ids]
        with patch("backend.app.services.llm.Groq", return_value=fake_client):
            chosen = resolve_groq_model(force_refresh=True)
        self.assertEqual(chosen, "openai/gpt-oss-120b")
        reset_model_cache()


class TestLangGraphAgents(unittest.TestCase):
    def test_intent_and_flight_code_detection(self) -> None:
        self.assertEqual(_heuristic_intent("Plan a 4-day trip to Goa", None), "plan_trip")
        self.assertEqual(_heuristic_intent("Track flight AI101", None), "flights")
        self.assertEqual(_heuristic_intent("Swap day 2 dinner for street food", {"days": []}), "refine_itinerary")
        self.assertEqual(_heuristic_intent("How much budget for Bali?", None), "budget")
        self.assertEqual(_extract_flight_code("Check status of flight 6E 204"), "6E204")
        self.assertEqual(_extract_flight_code("Track AI101 please"), "AI101")

    def test_full_plan_trip_graph_flow_with_mocks(self) -> None:
        fake_aviation = MagicMock()
        fake_aviation.search_flights.return_value = {
            "origin_iata": "HYD",
            "destination_iata": "GOI",
            "flights": [
                {
                    "airline": "IndiGo",
                    "flight_iata": "6E401",
                    "status": "scheduled",
                    "departure": {"iata": "HYD", "scheduled_display": "Dec 23, 09:00"},
                    "arrival": {"iata": "GOI", "scheduled_display": "Dec 23, 10:25"},
                }
            ],
            "source": "aviationstack",
            "note": "Live AviationStack data for HYD → GOI (1 flight(s)).",
        }

        fake_tavily = MagicMock()
        fake_tavily.search_destination.return_value = {
            "results": [{"title": "Goa Guide", "url": "https://example.com/goa", "content": "Beaches & Latin Quarter", "source": "tavily"}]
        }
        fake_tavily.search_hotels.return_value = {
            "results": [{"title": "Goa Hotels", "url": "https://example.com/hotels", "content": "Boutique stays in Fontainhas", "source": "tavily"}]
        }
        fake_tavily.search_weather_tips.return_value = {
            "results": [{"title": "Goa Weather", "url": "https://example.com/weather", "content": "Pleasant December breeze", "source": "tavily"}]
        }

        with (
            patch("backend.app.agents.nodes.is_groq_available", return_value=False),
            patch("backend.app.agents.nodes.get_aviation_service", return_value=fake_aviation),
            patch("backend.app.agents.nodes.get_tavily_service", return_value=fake_tavily),
        ):
            graph = build_graph(checkpointer=MemorySaver())
            result = graph.invoke(
                {
                    "user_query": "Plan a 3-day trip from Hyderabad to Goa for 2 people under ₹30000",
                    "thread_id": "test-thread-1",
                    "trip_context": {},
                    "agent_trace": [],
                    "sources": [],
                },
                config={"configurable": {"thread_id": "test-thread-1"}},
            )

        self.assertEqual(result["intent"], "plan_trip")
        self.assertEqual(result["trip_context"]["origin"], "Hyderabad")
        self.assertEqual(result["trip_context"]["destination"], "Goa")
        self.assertEqual(result["trip_context"]["currency"], "INR")
        self.assertEqual(len(result["flight_results"]), 1)
        self.assertEqual(len(result["structured_itinerary"]["days"]), 3)
        self.assertIsNotNone(result["budget_breakdown"])
        self.assertGreaterEqual(len(result["sources"]), 3)
        agents_run = [step["agent"] for step in result["agent_trace"]]
        self.assertEqual(
            agents_run,
            ["Supervisor", "Flight Agent", "Research Agent", "Itinerary Agent", "Budget Agent", "Responder"],
        )


if __name__ == "__main__":
    unittest.main()
