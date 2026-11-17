"""The one SQLAlchemy engine / session factory for the whole process.

Every module imports SessionLocal (or the get_session dependency) from here
rather than building its own pool. Schema is owned by Alembic
(`alembic -c db/alembic.ini upgrade head`); nothing here creates tables.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.settings import settings

DATABASE_URL = settings.database_url

# pool_pre_ping: Postgres restarts / idle-connection reaping on the host
# would otherwise surface as a failed first query after a quiet period.
engine = create_engine(
    DATABASE_URL,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_pre_ping=True,
    pool_recycle=1800,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope(session: Session | None = None) -> Iterator[Session]:
    """Yields the caller's session untouched, or a fresh one that is closed
    afterwards. Lets repository functions join a caller's transaction (tests,
    multi-step services) or run standalone."""
    if session is not None:
        yield session
        return
    with SessionLocal() as own:
        yield own


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def model_to_dict(obj: Any) -> dict[str, Any] | None:
    if obj is None:
        return None
    res: dict[str, Any] = {}
    for c in obj.__table__.columns:
        val = getattr(obj, c.name)
        res[c.name] = val.isoformat(timespec="seconds") if isinstance(val, datetime) else val
    return res
