"""SQLAlchemy database engine and scoped session management."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, scoped_session, sessionmaker
from sqlalchemy.pool import StaticPool

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base declarative class for all ORM models."""


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None
db_session: scoped_session[Session] | None = None


def init_engine(database_url: str) -> Engine:
    """Create and configure the SQLAlchemy engine for PostgreSQL or SQLite."""
    global _engine, _session_factory, db_session

    if _engine is not None:
        dispose_db()

    is_sqlite = database_url.startswith("sqlite:")
    is_memory = ":memory:" in database_url

    engine_kwargs: dict = {
        "future": True,
        "pool_pre_ping": True,
    }

    if is_sqlite:
        engine_kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        if is_memory:
            engine_kwargs["poolclass"] = StaticPool
    else:
        # PostgreSQL production pool tuning for Render
        engine_kwargs["pool_size"] = 5
        engine_kwargs["max_overflow"] = 10
        engine_kwargs["pool_recycle"] = 1800
        engine_kwargs["pool_timeout"] = 30

    engine = create_engine(database_url, **engine_kwargs)

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _configure_sqlite(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            if not is_memory:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

    _engine = engine
    _session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    db_session = scoped_session(_session_factory)
    return engine


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("Database engine has not been initialized.")
    return _engine


def get_session() -> Session:
    if db_session is None:
        raise RuntimeError("Database session has not been initialized.")
    return db_session()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional context manager safe for background worker threads."""
    if _session_factory is None:
        raise RuntimeError("Database session factory has not been initialized.")
    session = _session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def remove_session() -> None:
    if db_session is not None:
        db_session.remove()


def create_tables() -> None:
    # Ensure all models are imported before creating metadata
    import models  # noqa: F401

    Base.metadata.create_all(bind=get_engine())


def check_db_health() -> tuple[bool, str]:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "ok"
    except Exception as exc:
        logger.error("Database health check failed: %s", type(exc).__name__)
        return False, type(exc).__name__


def dispose_db() -> None:
    global _engine, _session_factory, db_session
    if db_session is not None:
        try:
            db_session.remove()
        except Exception:
            pass
        db_session = None
    if _engine is not None:
        try:
            _engine.dispose()
        except Exception:
            pass
        _engine = None
    _session_factory = None
