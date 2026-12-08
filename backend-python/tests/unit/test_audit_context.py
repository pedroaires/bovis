"""Tests for audit event creation and command context."""

from datetime import datetime

import pytest

from bovis.application.context import CommandContext
from bovis.domain.audit import AuditEvent
from bovis.domain.errors import ValidationError


class TestAuditEvent:
    """Audit events capture required fields and English action names."""

    def test_audit_event_requires_fields(self) -> None:
        event = AuditEvent(
            actor_id=1,
            action="CATTLE_REGISTERED",
            entity_type="cattle",
            entity_id=10,
            request_id="req-1",
            timestamp=datetime(2026, 1, 15, 10, 0),
        )
        assert event.actor_id == 1
        assert event.action == "CATTLE_REGISTERED"
        assert event.entity_id == 10

    def test_action_must_be_uppercase_english(self) -> None:
        with pytest.raises(ValidationError):
            AuditEvent(
                actor_id=1,
                action="cattle_registered",
                entity_type="cattle",
                entity_id=10,
                request_id="req-1",
                timestamp=datetime.now(),
            )

    def test_entity_type_must_be_lowercase_english(self) -> None:
        with pytest.raises(ValidationError):
            AuditEvent(
                actor_id=1,
                action="CATTLE_REGISTERED",
                entity_type="Cattle",
                entity_id=10,
                request_id="req-1",
                timestamp=datetime.now(),
            )

    def test_empty_reason_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AuditEvent(
                actor_id=1,
                action="CATTLE_DELETED",
                entity_type="cattle",
                entity_id=10,
                request_id="req-1",
                timestamp=datetime.now(),
                reason="   ",
            )

    def test_requires_reason_for_destructive_actions(self) -> None:
        event = AuditEvent(
            actor_id=1,
            action="CATTLE_DELETED",
            entity_type="cattle",
            entity_id=10,
            request_id="req-1",
            timestamp=datetime.now(),
        )
        assert event.requires_reason()

    def test_reason_not_required_for_creation(self) -> None:
        event = AuditEvent(
            actor_id=1,
            action="CATTLE_REGISTERED",
            entity_type="cattle",
            entity_id=10,
            request_id="req-1",
            timestamp=datetime.now(),
        )
        assert not event.requires_reason()

    def test_to_dict_serializes_states(self) -> None:
        event = AuditEvent(
            actor_id=1,
            action="CATTLE_UPDATED",
            entity_type="cattle",
            entity_id=10,
            request_id="req-1",
            timestamp=datetime(2026, 1, 15, 10, 0),
            prior_state={"number": "123"},
            new_state={"number": "124"},
            related_transaction_id=99,
        )
        data = event.to_dict()
        assert data["action"] == "CATTLE_UPDATED"
        assert data["prior_state"] == {"number": "123"}
        assert data["new_state"] == {"number": "124"}
        assert data["related_transaction_id"] == 99


class TestCommandContext:
    """Command context carries actor and request identifiers."""

    def test_valid_context(self) -> None:
        context = CommandContext(actor_id=5, request_id="req-1")
        assert context.actor_id == 5
        assert context.request_id == "req-1"

    def test_invalid_actor_rejected(self) -> None:
        with pytest.raises(ValueError):
            CommandContext(actor_id=0, request_id="req-1")

    def test_empty_request_id_rejected(self) -> None:
        with pytest.raises(ValueError):
            CommandContext(actor_id=1, request_id="   ")
