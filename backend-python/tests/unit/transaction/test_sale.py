from datetime import date
from decimal import Decimal

import pytest

from bovis.domain.cattle import CattleStatus
from bovis.domain.errors import DomainError
from bovis.domain.transaction import PricingModel

from .test_purchase import CONTEXT, purchase
from .test_transaction_domain import NOW


async def prepare_sale(e):
    await purchase(
        e,
        items=[
            {"cattle_number": number, "breed_id": 1, "unit_price": Decimal("100")}
            for number in ("A1", "A2")
        ],
    )
    await e.uow.commit()
    return sorted(e.cattle.committed, reverse=True)


async def sale(e, ids, key="sale", **changes):
    payload = {
        "transaction_date": date(2026, 12, 5),
        "pricing_model": PricingModel.BY_WEIGHT,
        "counterparty": "Buyer",
        "description": None,
        "adjustment": Decimal("-5"),
        "items": [
            {"cattle_id": i, "commercial_weight": Decimal("210.25"), "unit_price": Decimal("2.50")}
            for i in ids
        ],
    }
    payload.update(changes)
    return await e.commands.sale(CONTEXT, idempotency_key=key, **payload)


async def test_sale_sorted_locks_snapshots_totals_audit_and_replay(env):
    ids = await prepare_sale(env)
    response = await sale(env, ids)
    await env.uow.commit()
    assert env.uow.lock_order == [("cattle", i) for i in sorted(ids)]
    assert response["subtotal"] == "1051.26" and response["total"] == "1046.26"
    assert all(c.status == "SOLD" for c in env.cattle.committed.values())
    assert all(
        e.related_transaction_id == response["id"]
        for e in env.events.committed.values()
        if e.new_status == "SOLD"
    )
    assert len(env.audit.committed) == 6
    assert await sale(env, ids) == response
    assert not env.weighings.committed
    with pytest.raises(DomainError):
        await sale(env, ids, counterparty="Changed")


@pytest.mark.parametrize(
    "status,archived",
    [
        (CattleStatus.SOLD, False),
        (CattleStatus.DEAD, False),
        (CattleStatus.REMOVED, False),
        (CattleStatus.ON_FARM, True),
    ],
)
async def test_sale_ineligible_cattle(env, status, archived):
    ids = await prepare_sale(env)
    cattle = await env.cattle.get(ids[0])
    cattle.status = status
    cattle.archived_at = NOW if archived else None
    await env.cattle.save(cattle)
    with pytest.raises(DomainError):
        await sale(env, ids)
    await env.uow.rollback()
    assert len(env.transactions.committed) == 1 and not env.audit.staged


@pytest.mark.parametrize("category", ["lifecycle", "transaction", "weighing", "treatment"])
async def test_backdated_sale_blocks_every_later_history_category(env, category):
    ids = await prepare_sale(env)
    env.transactions.history.append(
        {"category": category, "id": 999, "cattle_id": ids[0], "date": date(2026, 12, 6)}
    )
    with pytest.raises(DomainError):
        await sale(env, ids)
    await env.uow.rollback()
    assert all(c.status == "ON_FARM" for c in env.cattle.committed.values())
    assert len(env.transactions.committed) == 1


@pytest.mark.parametrize("kind", ["missing", "duplicate", "future", "before_registration"])
async def test_sale_invalid_inputs(env, kind):
    ids = await prepare_sale(env)
    if kind == "missing":
        ids.append(9999)
    if kind == "duplicate":
        ids.append(ids[0])
    changes = {}
    if kind == "future":
        changes["transaction_date"] = date(2027, 1, 1)
    if kind == "before_registration":
        changes["transaction_date"] = date(2026, 11, 1)
    with pytest.raises(DomainError):
        await sale(env, ids, **changes)
    await env.uow.rollback()
    assert len(env.transactions.committed) == 1


async def test_sale_failure_after_staging_rolls_back_cattle_and_history(env):
    ids = await prepare_sale(env)
    original = env.audit.append
    calls = 0

    async def fail(event):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("audit unavailable")
        await original(event)

    env.audit.append = fail
    with pytest.raises(RuntimeError):
        try:
            await sale(env, ids)
        finally:
            await env.uow.rollback()
    assert all(c.status == "ON_FARM" for c in env.cattle.committed.values())
    assert len(env.events.committed) == 2 and not env.events.staged
    assert not env.audit.staged and len(env.transactions.committed) == 1
