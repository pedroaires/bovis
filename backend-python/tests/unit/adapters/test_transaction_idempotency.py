from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects.postgresql import dialect
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.domain.errors import DomainError
from bovis.infrastructure.adapters.transaction_idempotency import (
    SQLAlchemyTransactionIdempotencyStore,
    claim_query,
    record_query,
)
from bovis.infrastructure.fakes.clock import FixedClock

NOW = datetime(2026, 12, 8)
CLOCK = FixedClock(NOW.date(), NOW)


def result(value):
    mock = MagicMock()
    mock.scalar_one_or_none.return_value = value
    mock.scalar_one.return_value = value
    return mock


def test_claim_is_unique_and_row_lock_is_explicit():
    sql = str(claim_query(1, "PURCHASE", "key", "hash", CLOCK, 60).compile(dialect=dialect()))
    assert "ON CONFLICT (user_id, operation, key) DO NOTHING" in sql
    assert "RETURNING idempotency_records.id" in sql
    assert "FOR UPDATE" in str(
        record_query(1, "PURCHASE", "key", for_update=True).compile(dialect=dialect())
    )


async def test_new_claim_waits_for_business_completion_without_commit():
    session = AsyncMock(spec=AsyncSession)
    session.execute.return_value = result(123)
    store = SQLAlchemyTransactionIdempotencyStore(session, CLOCK)
    assert await store.claim(1, "PURCHASE", "key", "hash") is None
    session.commit.assert_not_called()


async def test_matching_replay_changed_hash_and_expired_reclaim():
    session = AsyncMock(spec=AsyncSession)
    record = SimpleNamespace(
        request_hash="hash",
        response_status=201,
        response_body={"id": 10},
        expires_at=NOW + timedelta(seconds=60),
        created_at=NOW,
    )
    store = SQLAlchemyTransactionIdempotencyStore(session, CLOCK, ttl_seconds=120)
    session.execute.side_effect = [result(None), result(record)]
    assert await store.claim(1, "PURCHASE", "key", "hash") == {"status": 201, "body": {"id": 10}}
    session.execute.side_effect = [result(None), result(record)]
    with pytest.raises(DomainError):
        await store.claim(1, "PURCHASE", "key", "changed")
    record.expires_at = NOW - timedelta(seconds=1)
    session.execute.side_effect = [result(None), result(record)]
    assert await store.claim(1, "PURCHASE", "key", "changed") is None
    assert record.request_hash == "changed" and record.response_status == 0
    session.execute.side_effect = [result(record)]
    await store.store(1, "PURCHASE", "key", "changed", {"status": 201, "body": {"id": 20}})
    assert record.response_body == {"id": 20} and record.expires_at == NOW + timedelta(seconds=120)
    session.commit.assert_not_called()
