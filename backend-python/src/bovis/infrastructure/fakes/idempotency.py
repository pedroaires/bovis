"""Fake idempotency store for unit tests."""

from __future__ import annotations

from typing import Any

from bovis.application.ports import IdempotencyStore


class FakeIdempotencyStore(IdempotencyStore):
    """In-memory idempotency store that supports replay and conflict detection."""

    def __init__(self) -> None:
        """Initialize empty storage."""
        self._records: dict[tuple[int, str, str], dict[str, Any]] = {}

    async def get(
        self,
        user_id: int,
        operation: str,
        key: str,
    ) -> dict[str, Any] | None:
        """Return the stored response for a key, if any."""
        record = self._records.get((user_id, operation, key))
        if record is None:
            return None
        return record["response"]  # type: ignore[no-any-return]

    async def store(
        self,
        user_id: int,
        operation: str,
        key: str,
        request_hash: str,
        response: dict[str, Any],
    ) -> None:
        """Store a response bound to a key and request hash."""
        existing = self._records.get((user_id, operation, key))
        if existing is not None and existing["request_hash"] != request_hash:
            raise ConflictError("idempotency key reused with different payload")
        self._records[(user_id, operation, key)] = {
            "request_hash": request_hash,
            "response": response,
        }

    def has_record(self, user_id: int, operation: str, key: str) -> bool:
        """Return True if a record exists for the composite key."""
        return (user_id, operation, key) in self._records


class ConflictError(Exception):
    """Raised when an idempotency key is reused with a different payload."""
