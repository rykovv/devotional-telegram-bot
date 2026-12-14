"""Async SQLAlchemy engine and session factory (no import-time side effects)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def create_engine_from_url(database_url: str, *, echo: bool = False) -> AsyncEngine:
    """Create an AsyncEngine configured for PostgreSQL (psycopg 3) or SQLite (tests)."""
    kwargs: dict[str, object] = {"echo": echo}
    if not database_url.startswith("sqlite"):
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = 10
        kwargs["max_overflow"] = 20
    return create_async_engine(database_url, **kwargs)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory with expire_on_commit=False."""
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
