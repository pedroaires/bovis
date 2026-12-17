"""Application command context carrying actor and request identifiers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CommandContext:
    """Immutable context passed into every application use case.

    The actor identity is derived from the access token. It is never accepted
    from business payloads.
    """

    actor_id: int
    request_id: str

    def __post_init__(self) -> None:
        """Validate required context fields."""
        if self.actor_id < 1:
            raise ValueError("actor_id must be a positive integer")
        if not self.request_id.strip():
            raise ValueError("request_id is required")


__all__ = ["CommandContext"]
