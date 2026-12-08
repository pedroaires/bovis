"""Fake audit store for unit tests.

Staged audit events can be committed or rolled back alongside a unit of work.
"""

from __future__ import annotations

from typing import Any

from bovis.application.ports import AuditStore
from bovis.domain.audit import AuditEvent


class RecordingAuditStore(AuditStore):
    """In-memory audit store that supports commit/rollback for unit tests."""

    def __init__(self) -> None:
        """Initialize empty staged and committed storage."""
        self._staged: list[AuditEvent] = []
        self._committed: list[AuditEvent] = []

    async def append(self, event: AuditEvent) -> None:
        """Stage an audit event."""
        self._staged.append(event)

    def commit(self) -> None:
        """Move staged events to committed storage."""
        self._committed.extend(self._staged)
        self._staged.clear()

    def rollback(self) -> None:
        """Discard staged events."""
        self._staged.clear()

    @property
    def staged(self) -> list[AuditEvent]:
        """Return staged events (read-only for assertions)."""
        return self._staged.copy()

    @property
    def committed(self) -> list[AuditEvent]:
        """Return committed events (read-only for assertions)."""
        return self._committed.copy()

    def to_dicts(self) -> list[dict[str, Any]]:
        """Return committed events as dictionaries."""
        return [event.to_dict() for event in self._committed]


__all__ = ["RecordingAuditStore"]
