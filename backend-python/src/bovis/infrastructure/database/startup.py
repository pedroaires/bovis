"""Development database startup and readiness helpers.

These helpers intentionally do not perform schema upgrades. A fresh empty
database receives the current schema via ``create_all``; an incompatible
existing schema must be reset explicitly.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from bovis.infrastructure.database.models import Base

ReadinessChecker = Callable[[], Awaitable[bool]]


async def create_database_schema(engine: AsyncEngine) -> None:
    """Create all backend-owned tables from current model metadata."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def check_database_readiness(engine: AsyncEngine) -> bool:
    """Return True when PostgreSQL is reachable and answers a simple query."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001
        return False


def create_database_readiness_checker(engine: AsyncEngine) -> ReadinessChecker:
    """Return a callable that checks PostgreSQL readiness on demand."""

    async def _check() -> bool:
        return await check_database_readiness(engine)

    return _check


__all__ = [
    "create_database_schema",
    "check_database_readiness",
    "create_database_readiness_checker",
]
