"""Deterministic identifier generator for unit tests."""

from __future__ import annotations


class DeterministicIdentifier:
    """Generates sequential identifiers starting from a given value."""

    def __init__(self, start: int = 1) -> None:
        """Initialize with a starting identifier."""
        self._next = start

    def next_id(self) -> int:
        """Return the next identifier and advance the counter."""
        current = self._next
        self._next += 1
        return current
