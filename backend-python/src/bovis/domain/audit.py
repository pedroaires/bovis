"""Audit event value object."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .errors import ValidationError


@dataclass(frozen=True)
class AuditEvent:
    """Durable evidence of a committed material command.

    Audit events are created after a command commits successfully. They are
    not created for rolled-back commands.
    """

    actor_id: int
    action: str
    entity_type: str
    entity_id: int
    request_id: str
    timestamp: datetime
    prior_state: dict[str, Any] = field(default_factory=dict)
    new_state: dict[str, Any] = field(default_factory=dict)
    reason: str | None = None
    related_transaction_id: int | None = None

    def __post_init__(self) -> None:
        """Validate required fields and English action names."""
        if not self.action:
            raise ValidationError("audit action is required")
        if self.action != self.action.upper():
            raise ValidationError("audit action must be uppercase English")
        if self.entity_type != self.entity_type.lower():
            raise ValidationError("entity_type must be lowercase English")
        if self.reason is not None and not self.reason.strip():
            raise ValidationError("reason cannot be empty when provided")

    def requires_reason(self) -> bool:
        """Return True when the action category typically requires a reason."""
        return any(
            suffix in self.action
            for suffix in (
                "DELETE",
                "REMOVE",
                "REVERSE",
                "DEATH",
            )
        )

    def to_dict(self) -> dict[str, Any]:
        """Return the audit event as a JSON-serializable dictionary."""
        return {
            "actor_id": self.actor_id,
            "action": self.action,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "request_id": self.request_id,
            "timestamp": self.timestamp.isoformat(),
            "prior_state": self.prior_state,
            "new_state": self.new_state,
            "reason": self.reason,
            "related_transaction_id": self.related_transaction_id,
        }


__all__ = ["AuditEvent"]
