"""SQLAlchemy-backed idempotency record adapter."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.ports import IdempotencyStore
from bovis.infrastructure.database.models import IdempotencyRecord


class SQLAlchemyIdempotencyStore(IdempotencyStore):
    """Persist idempotency records inside the business transaction."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        ttl_seconds: int = 86400,
    ) -> None:
        """Initialize with the shared session and record lifetime."""
        self._session = session
        self._ttl_seconds = ttl_seconds

    async def get(
        self,
        user_id: int,
        operation: str,
        key: str,
    ) -> dict[str, Any] | None:
        """Return the stored response for a key, if any."""
        result = await self._session.execute(
            select(IdempotencyRecord).where(
                IdempotencyRecord.user_id == user_id,
                IdempotencyRecord.operation == operation,
                IdempotencyRecord.key == key,
            )
        )
        record = result.scalar_one_or_none()
        if record is None:
            return None
        return {
            "status": record.response_status,
            "body": record.response_body,
        }

    async def store(
        self,
        user_id: int,
        operation: str,
        key: str,
        request_hash: str,
        response: dict[str, Any],
    ) -> None:
        """Store or verify a response bound to a key and request hash."""
        result = await self._session.execute(
            select(IdempotencyRecord).where(
                IdempotencyRecord.user_id == user_id,
                IdempotencyRecord.operation == operation,
                IdempotencyRecord.key == key,
            )
        )
        existing = result.scalar_one_or_none()
        if existing is not None and existing.request_hash != request_hash:
            raise IdempotencyConflictError("idempotency key reused with different payload")

        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=self._ttl_seconds)
        record = IdempotencyRecord(
            user_id=user_id,
            operation=operation,
            key=key,
            request_hash=request_hash,
            response_status=response.get("status", 200),
            response_body=response.get("body", {}),
            expires_at=expires_at,
            created_at=now,
        )
        self._session.add(record)


class IdempotencyConflictError(Exception):
    """Raised when an idempotency key is reused with a different payload."""


__all__ = [
    "SQLAlchemyIdempotencyStore",
    "IdempotencyConflictError",
]
