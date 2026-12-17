from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from bovis.application.context import CommandContext
from bovis.application.weighing import IdempotentWeighingBatch
from bovis.domain.transaction import TransactionConflictError
from bovis.domain.weighing import Weighing
from bovis.infrastructure.fakes.transaction import TransactionIdempotencyStore


async def test_batch_replays_without_creating_more_measurements_and_is_scoped():
    now = datetime(2026, 1, 1)
    create = AsyncMock(
        return_value=[
            Weighing(
                id=1,
                cattle_id=1,
                weight=Decimal("300"),
                recorded_date=date(2026, 1, 1),
                actor_id=1,
                created_at=now,
                updated_at=now,
                version=1,
            )
        ]
    )
    store = TransactionIdempotencyStore()
    handler = IdempotentWeighingBatch(create, store)
    context = CommandContext(1, "r")
    items = [{"cattle_id": 1, "weight": "300", "recorded_date": "2026-01-01"}]
    first = await handler(context, items=items, idempotency_key="batch-1")
    store.commit()
    assert await handler(context, items=items, idempotency_key="batch-1") == first
    assert create.await_count == 1
    with pytest.raises(TransactionConflictError):
        await handler(context, items=[{**items[0], "weight": "400"}], idempotency_key="batch-1")
    await handler(CommandContext(2, "r"), items=items, idempotency_key="batch-1")
    assert create.await_count == 2


async def test_failed_batch_does_not_store_a_successful_replay():
    create = AsyncMock(side_effect=ValueError("invalid batch"))
    store = TransactionIdempotencyStore()
    handler = IdempotentWeighingBatch(create, store)
    with pytest.raises(ValueError):
        await handler(CommandContext(1, "r"), items=[], idempotency_key="batch-1")
    store.rollback()
    assert await store.get(1, "WEIGHING_BATCH", "batch-1") is None
