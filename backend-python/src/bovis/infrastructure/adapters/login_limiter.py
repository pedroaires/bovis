"""In-memory login-attempt limiter.

This adapter is intentionally process-local. A shared store is deferred until
multi-instance deployments are required.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from bovis.application.ports import LoginLimiter


class InMemoryLoginLimiter(LoginLimiter):
    """Process-local login-attempt counter with time-window expiry."""

    def __init__(self, limit: int = 5, window_seconds: int = 900) -> None:
        """Initialize with an attempt limit and time window."""
        self.limit = limit
        self.window_seconds = window_seconds
        self._attempts: dict[str, list[datetime]] = {}

    async def record_attempt(self, email: str) -> int:
        """Record one failed attempt and return the count in the current window."""
        normalized = email.strip().lower()
        now = datetime.now(UTC)
        window_start = now - timedelta(seconds=self.window_seconds)
        records = self._attempts.get(normalized, [])
        records = [timestamp for timestamp in records if timestamp >= window_start]
        records.append(now)
        self._attempts[normalized] = records
        return len(records)

    def is_limited(self, email: str) -> bool:
        """Return True when attempts in the current window meet or exceed the limit."""
        normalized = email.strip().lower()
        now = datetime.now(UTC)
        window_start = now - timedelta(seconds=self.window_seconds)
        records = self._attempts.get(normalized, [])
        active = [timestamp for timestamp in records if timestamp >= window_start]
        return len(active) >= self.limit

    def reset(self, email: str) -> None:
        """Clear attempts for an email after successful authentication."""
        self._attempts.pop(email.strip().lower(), None)


__all__ = ["InMemoryLoginLimiter"]
