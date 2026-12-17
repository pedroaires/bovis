"""Public health endpoints."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Depends, status

router = APIRouter(tags=["health"])

ReadinessChecker = Callable[[], Awaitable[bool]]


async def _default_readiness() -> bool:
    """Default readiness checker that reports ready.

    This default allows the application to start and be inspected without a
    running PostgreSQL instance. A production wiring override supplies a real
    database readiness check.
    """
    return True


@router.get("/health/live", status_code=status.HTTP_200_OK)
def liveness() -> dict[str, str]:
    """Return process liveness status."""
    return {"status": "ok"}


@router.get("/health/ready", status_code=status.HTTP_200_OK)
async def readiness(
    ready: bool = Depends(_default_readiness),
) -> dict[str, str]:
    """Return readiness status.

    When a database readiness checker is wired, this endpoint distinguishes
    process availability from database availability.
    """
    if ready:
        return {"status": "ok"}
    return {"status": "not_ready"}


__all__ = ["router", "ReadinessChecker", "_default_readiness"]
