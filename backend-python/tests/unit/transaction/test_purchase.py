from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from bovis.application.context import CommandContext
from bovis.application.transaction import TransactionCommands
from bovis.domain.cattle import Breed
from bovis.domain.errors import DomainError
from bovis.domain.transaction import PricingModel
from bovis.infrastructure.fakes.audit import RecordingAuditStore
from bovis.infrastructure.fakes.cattle import (
    InMemoryBreedRepository,
    InMemoryCattleRepository,
    InMemoryCattleStatusEventRepository,
)
from bovis.infrastructure.fakes.clock import FixedClock
from bovis.infrastructure.fakes.identifier import DeterministicIdentifier
from bovis.infrastructure.fakes.transaction import (
    InMemoryTransactionRepository,
    TransactionIdempotencyStore,
)
from bovis.infrastructure.fakes.unit_of_work import FakeUnitOfWork
from bovis.infrastructure.fakes.weighing import InMemoryWeighingRepository

from .test_transaction_domain import NOW

CONTEXT = CommandContext(actor_id=1, request_id="transaction-test")


@pytest.fixture
async def env():
    e = SimpleNamespace(
        breeds=InMemoryBreedRepository(),
        cattle=InMemoryCattleRepository(),
        events=InMemoryCattleStatusEventRepository(),
        audit=RecordingAuditStore(),
        idempotency=TransactionIdempotencyStore(),
        uow=FakeUnitOfWork(),
        weighings=InMemoryWeighingRepository(),
    )
    e.transactions = InMemoryTransactionRepository(e.cattle, e.events, e.weighings)
    for name in ("breeds", "cattle", "events", "audit", "idempotency", "transactions", "weighings"):
        e.uow.register_repository(name, getattr(e, name))
    await e.breeds.add(Breed(1, "angus", "Angus", NOW, NOW))
    e.breeds.commit()
    e.commands = TransactionCommands(
        transactions=e.transactions,
        breeds=e.breeds,
        cattle=e.cattle,
        events=e.events,
        audit=e.audit,
        idempotency=e.idempotency,
        identifier=DeterministicIdentifier(start=100),
        clock=FixedClock(NOW.date(), NOW),
        uow=e.uow,
    )
    return e


def purchase_payload(**changes):
    payload = {
        "transaction_date": date(2026, 12, 1),
        "pricing_model": PricingModel.BY_HEAD,
        "counterparty": "Source farm",
        "description": None,
        "adjustment": Decimal("0"),
        "items": [{"cattle_number": "A1", "breed_id": 1, "unit_price": Decimal("100")}],
    }
    payload.update(changes)
    return payload


async def purchase(e, key="purchase", **changes):
    return await e.commands.purchase(CONTEXT, idempotency_key=key, **purchase_payload(**changes))


async def test_purchase_atomic_snapshots_status_audit_and_replay(env):
    response = await purchase(env)
    await env.uow.commit()
    assert response["total"] == "100.00"
    cattle = list(env.cattle.committed.values())[0]
    assert cattle.origin == "PURCHASE" and cattle.status == "ON_FARM"
    event = list(env.events.committed.values())[0]
    assert event.related_transaction_id == response["id"]
    assert len(env.audit.committed) == 2
    assert all(a.actor_id == 1 and a.request_id == CONTEXT.request_id for a in env.audit.committed)
    assert not env.weighings.committed
    assert await purchase(env) == response
    assert len(env.transactions.committed) == 1 and not env.audit.staged
    with pytest.raises(DomainError, match="idempotency"):
        await purchase(env, counterparty="Different")


@pytest.mark.parametrize(
    "changes",
    [
        {"items": [{"cattle_number": "A1", "breed_id": 999, "unit_price": Decimal("100")}]},
        {"transaction_date": date(2027, 1, 1)},
        {"items": []},
        {"items": [{"cattle_number": "A1", "breed_id": 1, "unit_price": Decimal("-1")}]},
    ],
)
async def test_invalid_purchase_rolls_back(env, changes):
    with pytest.raises(DomainError):
        try:
            await purchase(env, **changes)
        finally:
            await env.uow.rollback()
    assert not env.transactions.committed and not env.cattle.staged
    assert not env.events.staged and not env.audit.staged


async def test_purchase_number_conflict_and_duplicate_batch(env):
    await purchase(env)
    await env.uow.commit()
    for items in (
        purchase_payload()["items"],
        [*purchase_payload()["items"], *purchase_payload()["items"]],
    ):
        with pytest.raises(DomainError):
            await purchase(env, key="other", items=items)
        await env.uow.rollback()
    assert len(env.cattle.committed) == 1 and len(env.transactions.committed) == 1


async def test_audit_failure_rolls_back_business_and_idempotency(env):
    async def fail(event):
        raise RuntimeError("audit unavailable")

    env.audit.append = fail
    with pytest.raises(RuntimeError):
        try:
            await purchase(env)
        finally:
            await env.uow.rollback()
    assert not env.cattle.staged and not env.transactions.staged
    assert not env.events.staged
    assert await env.idempotency.claim(1, "PURCHASE", "purchase", "new") is None
