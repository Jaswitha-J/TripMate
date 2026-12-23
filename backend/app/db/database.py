"""Database engine, session factory, and LangGraph checkpointer lifecycle.

Uses PostgreSQL + `PostgresSaver` whenever `DATABASE_URL` is reachable.
If PostgreSQL cannot be reached (for example, wrong credentials or stopped service)
and `ALLOW_SQLITE_FALLBACK=True`, falls back gracefully to a local SQLite database
with LangGraph `MemorySaver` while logging a clear warning and exposing it on `/api/health`.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any, Generator, Optional

from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import get_settings
from backend.app.db.models import Base

logger = logging.getLogger(__name__)

_engine: Optional[Engine] = None
_SessionLocal: Optional[sessionmaker[Session]] = None
_pg_pool: Any = None
_checkpointer: Any = None
_db_backend: str = "uninitialized"
_db_warning: Optional[str] = None
_checkpointer_type: str = "uninitialized"


def _sanitize_error(exc: Exception) -> str:
    """Summarize DB error without ever leaking credentials."""
    msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
    # Strip any connection string remnants just in case
    if "postgresql://" in msg or "postgres://" in msg:
        return f"{type(exc).__name__}: database connection failed"
    return f"{type(exc).__name__}: {msg[:240]}"


def _init_postgres(database_url: str, psycopg_dsn: str) -> tuple[Engine, Any, Any]:
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg_pool import ConnectionPool

    engine = create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 4},
        future=True,
    )
    # Probe connection immediately
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))

    Base.metadata.create_all(bind=engine)

    # Set up LangGraph PostgresSaver with autocommit pool
    pool = ConnectionPool(
        conninfo=psycopg_dsn,
        min_size=1,
        max_size=10,
        timeout=5.0,
        kwargs={"autocommit": True, "prepare_threshold": 0},
        open=True,
    )
    saver = PostgresSaver(pool)
    saver.setup()
    return engine, pool, saver


def _init_sqlite(sqlite_url: str) -> tuple[Engine, MemorySaver]:
    connect_args = {"check_same_thread": False} if sqlite_url.startswith("sqlite") else {}
    engine = create_engine(sqlite_url, connect_args=connect_args, future=True)
    Base.metadata.create_all(bind=engine)
    return engine, MemorySaver()


def init_db(force_url: Optional[str] = None) -> dict[str, Any]:
    """Initialize SQLAlchemy engine, create tables, and prepare LangGraph checkpointer."""
    global _engine, _SessionLocal, _pg_pool, _checkpointer
    global _db_backend, _db_warning, _checkpointer_type

    close_db()
    settings = get_settings()
    target_url = force_url or settings.database_url
    _db_warning = None

    if target_url.startswith(("postgresql", "postgres")) and not force_url:
        try:
            _engine, _pg_pool, _checkpointer = _init_postgres(
                target_url, settings.psycopg_dsn()
            )
            _db_backend = "postgresql"
            _checkpointer_type = "PostgresSaver"
            logger.info("Connected to PostgreSQL and initialized PostgresSaver.")
        except Exception as exc:
            reason = _sanitize_error(exc)
            if not settings.allow_sqlite_fallback:
                raise
            _db_warning = (
                f"PostgreSQL unavailable ({reason}). Using local SQLite fallback "
                "until DATABASE_URL credentials/server are fixed."
            )
            logger.warning(_db_warning)
            _engine, _checkpointer = _init_sqlite(settings.sqlite_fallback_url)
            _pg_pool = None
            _db_backend = "sqlite"
            _checkpointer_type = "MemorySaver"
    else:
        _engine, _checkpointer = _init_sqlite(target_url)
        _pg_pool = None
        _db_backend = "sqlite" if target_url.startswith("sqlite") else "custom"
        _checkpointer_type = "MemorySaver"
        logger.info("Initialized %s database backend.", _db_backend)

    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return get_db_status()


def close_db() -> None:
    """Close database engine and Postgres connection pool cleanly."""
    global _engine, _SessionLocal, _pg_pool, _checkpointer
    global _db_backend, _checkpointer_type

    if _pg_pool is not None:
        try:
            _pg_pool.close()
        except Exception:
            pass
        _pg_pool = None

    if _engine is not None:
        try:
            _engine.dispose()
        except Exception:
            pass
        _engine = None

    _SessionLocal = None
    _checkpointer = None
    _db_backend = "uninitialized"
    _checkpointer_type = "uninitialized"


def get_engine() -> Engine:
    if _engine is None:
        init_db()
    assert _engine is not None
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    if _SessionLocal is None:
        init_db()
    assert _SessionLocal is not None
    return _SessionLocal


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a SQLAlchemy session."""
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """Context manager for non-request DB operations."""
    factory = get_session_factory()
    db = factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_checkpointer() -> Any:
    """Return active LangGraph checkpointer (`PostgresSaver` or `MemorySaver`)."""
    if _checkpointer is None:
        init_db()
    return _checkpointer


def get_db_status() -> dict[str, Any]:
    """Return non-sensitive database health summary."""
    return {
        "backend": _db_backend,
        "checkpointer": _checkpointer_type,
        "fallback_active": _db_warning is not None,
        "warning": _db_warning,
    }
