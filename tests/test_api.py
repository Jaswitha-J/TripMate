"""Integration tests for TripMate AI FastAPI endpoints."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.db import database as db_mod
from backend.app.main import create_app


class TestTripMateAPI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self.tmpdir.name) / "test_tripmate.db"
        self.db_url = f"sqlite:///{db_path.as_posix()}"
        # Force isolated SQLite DB during tests instead of touching real Postgres/local DB
        self._orig_init = db_mod.init_db
        self._patch_init = patch(
            "backend.app.main.init_db",
            side_effect=lambda: self._orig_init(force_url=self.db_url),
        )
        self._patch_init.start()
        self.app = create_app()
        self.client_ctx = TestClient(self.app)
        self.client = self.client_ctx.__enter__()

    def tearDown(self) -> None:
        self.client_ctx.__exit__(None, None, None)
        self._patch_init.stop()
        db_mod.close_db()
        self.tmpdir.cleanup()

    def test_health_and_frontend_assets(self) -> None:
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["database"]["backend"], "sqlite")
        self.assertIn("groq_configured", body["integrations"])

        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/css/styles.css").status_code, 200)
        self.assertEqual(self.client.get("/js/app.js").status_code, 200)
        self.assertEqual(self.client.get("/assets/logo.svg").status_code, 200)

    def test_airports_autocomplete(self) -> None:
        r = self.client.get("/api/flights/airports?q=hyd")
        self.assertEqual(r.status_code, 200)
        airports = r.json()["airports"]
        self.assertTrue(any(a["iata"] == "HYD" for a in airports))

    def test_trip_crud_packing_and_export(self) -> None:
        # Create
        create_res = self.client.post(
            "/api/trips",
            json={
                "origin": "HYD",
                "destination": "Goa",
                "start_date": "2026-12-26",
                "end_date": "2026-12-29",
                "travelers": 2,
                "budget_level": "moderate",
                "total_budget": 40000,
                "currency": "INR",
                "interests": ["Beaches", "Food & Dining"],
            },
        )
        self.assertEqual(create_res.status_code, 201)
        trip = create_res.json()
        trip_id = trip["id"]
        self.assertEqual(trip["duration_days"], 4)
        self.assertGreater(len(trip["packing_items"]), 10)

        # List & search
        list_res = self.client.get("/api/trips?search=Goa")
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual(len(list_res.json()["trips"]), 1)

        # Update
        patch_res = self.client.patch(f"/api/trips/{trip_id}", json={"status": "ready"})
        self.assertEqual(patch_res.status_code, 200)
        self.assertEqual(patch_res.json()["status"], "ready")

        # Packing CRUD
        add_p = self.client.post(
            f"/api/trips/{trip_id}/packing",
            json={"category": "Essentials", "item": "GoPro camera"},
        )
        self.assertEqual(add_p.status_code, 201)
        item_id = add_p.json()["id"]

        toggle_p = self.client.patch(
            f"/api/trips/{trip_id}/packing/{item_id}",
            json={"packed": True},
        )
        self.assertEqual(toggle_p.status_code, 200)
        self.assertTrue(toggle_p.json()["packed"])

        del_p = self.client.delete(f"/api/trips/{trip_id}/packing/{item_id}")
        self.assertEqual(del_p.status_code, 200)

        # Export Markdown
        exp = self.client.get(f"/api/trips/{trip_id}/export")
        self.assertEqual(exp.status_code, 200)
        self.assertIn("text/markdown", exp.headers["content-type"])
        self.assertIn("Goa", exp.text)

        # Delete
        del_res = self.client.delete(f"/api/trips/{trip_id}")
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(self.client.get(f"/api/trips/{trip_id}").status_code, 404)

    def test_chat_sync_and_stream_sse(self) -> None:
        mock_result = {
            "reply": "### 3-Day Jaipur Plan\nHere is your itinerary!",
            "intent": "plan_trip",
            "trip_context": {
                "origin": "DEL",
                "destination": "Jaipur",
                "duration_days": 3,
                "travelers": 2,
                "budget_level": "budget",
                "currency": "INR",
            },
            "itinerary": {
                "title": "3-Day Royal Jaipur",
                "overview": "Forts, bazaars, and street food.",
                "days": [{"day": 1, "theme": "Pink City", "neighborhood": "Old City", "activities": []}],
            },
            "flights": [],
            "flight_note": "",
            "hotels": [{"name": "Pearl Palace", "area": "Hathroi", "tier": "budget", "price_range": "₹2500/night", "why": "Iconic value stay"}],
            "budget": {"currency": "INR", "total_estimated": 22000, "per_person": 11000, "per_day": 7333, "categories": []},
            "tips": ["Start Amber Fort early."],
            "sources": [{"title": "Jaipur Guide", "url": "https://example.com/jaipur", "source": "tavily"}],
            "agent_trace": [{"agent": "Supervisor", "status": "done", "summary": "plan_trip", "duration_ms": 12}],
        }

        with patch("backend.app.api.routes_chat.run_trip_agent", return_value=mock_result):
            r = self.client.post("/api/chat", json={"message": "Plan 3 days in Jaipur from DEL"})
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertEqual(body["intent"], "plan_trip")
            self.assertIsNotNone(body["trip"])
            self.assertEqual(body["trip"]["destination"], "Jaipur")
            thread_id = body["thread_id"]

        # Thread persisted with both user & assistant messages
        t_res = self.client.get(f"/api/threads/{thread_id}")
        self.assertEqual(t_res.status_code, 200)
        self.assertEqual(len(t_res.json()["messages"]), 2)

        def fake_stream(**kwargs):
            yield {"event": "agent_start", "agent": "Supervisor", "message": "Routing"}
            yield {"event": "agent_step", "agent": "Supervisor", "status": "done", "summary": "plan_trip", "duration_ms": 5}
            yield {"event": "result", "data": mock_result}

        with patch("backend.app.api.routes_chat.stream_trip_agent", side_effect=fake_stream):
            with self.client.stream("POST", "/api/chat/stream", json={"message": "Refresh Jaipur", "thread_id": thread_id}) as s_res:
                self.assertEqual(s_res.status_code, 200)
                raw = "".join(s_res.iter_text())
        self.assertIn("event: meta", raw)
        self.assertIn("event: agent_step", raw)
        self.assertIn("event: final", raw)
        self.assertIn("3-Day Royal Jaipur", raw)


if __name__ == "__main__":
    unittest.main()
