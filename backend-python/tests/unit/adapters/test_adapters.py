"""Tests for SQLAlchemy-backed audit and idempotency adapters.

These tests use mocked async sessions so they run without PostgreSQL.
"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.domain.audit import AuditEvent
from bovis.infrastructure.adapters.audit import SQLAlchemyAuditStore
from bovis.infrastructure.adapters.idempotency import (
    IdempotencyConflictError,
    SQLAlchemyIdempotencyStore,
)
from bovis.infrastructure.database.models import AuditEvent as AuditEventORM
from bovis.infrastructure.database.models import IdempotencyRecord


class TestSQLAlchemyAuditStore:
    """Audit events are translated to ORM rows and staged without commit."""

    @pytest.fixture
    def session(self) -> AsyncMock:
        return AsyncMock(spec=AsyncSession)

    async def test_append_stages_orm_event(self, session: AsyncMock) -> None:
        store = SQLAlchemyAuditStore(session)
        event = AuditEvent(
            actor_id=1,
            action="CATTLE_REGISTERED",
            entity_type="cattle",
            entity_id=42,
            request_id="req-1",
            timestamp=datetime(2026, 1, 15, 10, 0),
            prior_state={"status": None},
            new_state={"status": "ON_FARM"},
            reason=None,
            related_transaction_id=None,
        )

        await store.append(event)

        session.add.assert_called_once()
        orm_event = session.add.call_args[0][0]
        assert isinstance(orm_event, AuditEventORM)
        assert orm_event.action == "CATTLE_REGISTERED"
        assert orm_event.entity_type == "cattle"
        assert orm_event.entity_id == 42
        session.commit.assert_not_called()


class TestSQLAlchemyIdempotencyStore:
    """Idempotency records store responses and detect payload conflicts."""

    @pytest.fixture
    def session(self) -> AsyncMock:
        return AsyncMock(spec=AsyncSession)

    def _make_result(self, record: IdempotencyRecord | None) -> MagicMock:
        result = MagicMock()
        result.scalar_one_or_none.return_value = record
        return result

    async def test_store_stages_new_record(self, session: AsyncMock) -> None:
        session.execute.return_value = self._make_result(None)
        store = SQLAlchemyIdempotencyStore(session)

        await store.store(
            user_id=1,
            operation="purchase",
            key="key-1",
            request_hash="hash-1",
            response={"status": 201, "body": {"id": 1}},
        )

        session.add.assert_called_once()
        record = session.add.call_args[0][0]
        assert isinstance(record, IdempotencyRecord)
        assert record.user_id == 1
        assert record.request_hash == "hash-1"

    async def test_get_returns_stored_response(self, session: AsyncMock) -> None:
        record = IdempotencyRecord(
            user_id=1,
            operation="purchase",
            key="key-1",
            request_hash="hash-1",
            response_status=201,
            response_body={"id": 1},
            expires_at=datetime(2026, 1, 16),
            created_at=datetime(2026, 1, 15),
        )
        session.execute.return_value = self._make_result(record)
        store = SQLAlchemyIdempotencyStore(session)

        response = await store.get(1, "purchase", "key-1")

        assert response == {"status": 201, "body": {"id": 1}}

    async def test_get_returns_none_for_missing_key(self, session: AsyncMock) -> None:
        session.execute.return_value = self._make_result(None)
        store = SQLAlchemyIdempotencyStore(session)

        response = await store.get(1, "purchase", "missing")

        assert response is None

    async def test_store_with_conflicting_payload_raises(self, session: AsyncMock) -> None:
        existing = IdempotencyRecord(
            user_id=1,
            operation="purchase",
            key="key-1",
            request_hash="hash-1",
            response_status=201,
            response_body={"id": 1},
            expires_at=datetime(2026, 1, 16),
            created_at=datetime(2026, 1, 15),
        )
        session.execute.return_value = self._make_result(existing)
        store = SQLAlchemyIdempotencyStore(session)

        with pytest.raises(IdempotencyConflictError):
            await store.store(
                user_id=1,
                operation="purchase",
                key="key-1",
                request_hash="hash-2",
                response={"status": 201, "body": {"id": 2}},
            )

        session.add.assert_not_called()
