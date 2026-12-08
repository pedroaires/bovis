"""Guarded development-only schema reset.

Reset drops and recreates backend-owned tables from current metadata. It is
refused in production and requires explicit confirmation and an enabled flag.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine

from bovis.config import Settings

from .models import Base


class ResetNotAllowedError(Exception):
    """Raised when a reset is requested in a disallowed configuration."""


async def reset_database(
    engine: AsyncEngine,
    settings: Settings,
    *,
    confirmed: bool = False,
) -> None:
    """Drop and recreate backend-owned tables when explicitly allowed.

    Args:
        engine: Async SQLAlchemy engine.
        settings: Validated settings.
        confirmed: Must be True; prevents accidental invocation.

    Raises:
        ResetNotAllowedError: When production mode, reset is disabled, or
            confirmation is missing.
    """
    if settings.is_production:
        raise ResetNotAllowedError("schema reset is not allowed in production")
    if not settings.allow_schema_reset:
        raise ResetNotAllowedError("schema reset is not enabled")
    if not confirmed:
        raise ResetNotAllowedError("schema reset requires explicit confirmation")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)


__all__ = [
    "ResetNotAllowedError",
    "reset_database",
]
