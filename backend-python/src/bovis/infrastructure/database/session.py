"""Async SQLAlchemy engine and session factory."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from bovis.config import Settings


def create_async_engine_from_settings(settings: Settings) -> AsyncEngine:
    """Create an async engine from validated settings."""
    return create_async_engine(settings.database_url)


def create_session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Return a session factory bound to *engine*."""
    return async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


__all__ = [
    "create_async_engine_from_settings",
    "create_session_factory",
]
