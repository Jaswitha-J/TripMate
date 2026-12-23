"""FastAPI application entrypoint for TripMate AI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.app.api import routes_chat, routes_flights, routes_health, routes_trips
from backend.app.config import ROOT_DIR, get_settings
from backend.app.db.database import close_db, init_db
from backend.app.services.llm import is_groq_available, resolve_groq_model

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

FRONTEND_DIR = ROOT_DIR / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    status = init_db()
    logger.info("TripMate AI started (%s) — DB: %s / %s", settings.app_env, status["backend"], status["checkpointer"])
    if status.get("warning"):
        logger.warning(status["warning"])
    if is_groq_available():
        active_model = resolve_groq_model()
        logger.info("Active Groq model: %s", active_model)
    yield
    close_db()
    logger.info("TripMate AI shutdown complete.")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="TripMate AI",
        description="Multi-agent AI travel planner powered by LangGraph, Groq, Tavily, and AviationStack.",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.parsed_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(routes_health.router)
    app.include_router(routes_flights.router)
    app.include_router(routes_trips.router)
    app.include_router(routes_chat.router)

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error. Please check server logs."},
        )

    # Serve frontend assets cleanly
    if FRONTEND_DIR.exists():
        for folder in ("css", "js", "assets"):
            sub = FRONTEND_DIR / folder
            if sub.exists():
                app.mount(f"/{folder}", StaticFiles(directory=str(sub)), name=folder)

        @app.get("/", include_in_schema=False)
        def serve_index():
            return FileResponse(str(FRONTEND_DIR / "index.html"))

        @app.get("/favicon.svg", include_in_schema=False)
        def serve_favicon():
            fav = FRONTEND_DIR / "assets" / "logo.svg"
            if fav.exists():
                return FileResponse(str(fav), media_type="image/svg+xml")
            return JSONResponse(status_code=404, content={"detail": "Not found"})

    return app


app = create_app()
