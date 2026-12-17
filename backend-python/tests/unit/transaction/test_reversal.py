from datetime import date

import pytest

from bovis.domain.errors import DomainError

from .test_purchase import CONTEXT, purchase
from .test_sale import prepare_sale, sale


async def reverse(e, transaction_id, key="reversal", reason="Posting error", **kwargs):
    return await e.commands.reverse(
        CONTEXT,
        transaction_id=transaction_id,
        idempotency_key=key,
        reason=reason,
        **kwargs,
    )


async def test_versioned_metadata_correction_and_audit(env):
    posted = await purchase(env)
    await env.uow.commit()
    response = await env.commands.correct_metadata(
        CONTEXT,
        transaction_id=posted["id"],
        version=1,
        counterparty="Corrected farm",
        description="Corrected description",
    )
    await env.uow.commit()
    assert response["version"] == 2 and response["counterparty"] == "Corrected farm"
    for field in ("items", "transaction_date", "subtotal", "total", "state", "operation"):
        assert response[field] == posted[field]
    assert env.audit.committed[-1].prior_state == posted
    with pytest.raises(DomainError):
        await env.commands.correct_metadata(
            CONTEXT,
            transaction_id=posted["id"],
            version=1,
            counterparty="Stale",
            description=None,
        )


@pytest.mark.parametrize("operation", ["PURCHASE", "SALE"])
async def test_safe_reversal_preserves_items_identity_history_and_replay(env, operation):
    ids = await prepare_sale(env)
    original_id = next(iter(env.transactions.committed))
    if operation == "SALE":
        original_id = (await sale(env, ids))["id"]
        await env.uow.commit()
    original = await env.transactions.get(original_id)
    prior_items = original.items
    env.uow.lock_requests.clear()
    response = await reverse(env, original_id)
    await env.uow.commit()
    assert env.uow.lock_order == [("cattle", i) for i in sorted(ids)]
    assert response["reversal_of_id"] == original_id
    retained = await env.transactions.get(original_id)
    assert retained.state == "REVERSED" and retained.reversal_id == response["id"]
    assert retained.items == prior_items and original.items == prior_items
    assert original.state == "POSTED"
    expected = "ON_FARM" if operation == "SALE" else "REMOVED"
    assert all(c.status == expected for c in env.cattle.committed.values())
    events = [
        e for e in env.events.committed.values() if e.related_transaction_id == response["id"]
    ]
    assert len(events) == 2 and all(e.reason == "Posting error" for e in events)
    assert all(e.effective_date == original.transaction_date for e in events)
    assert await reverse(env, original_id) == response
    with pytest.raises(DomainError):
        await reverse(env, original_id, key="duplicate")
    with pytest.raises(DomainError):
        await reverse(env, original_id, reason="Changed")
    assert not env.weighings.committed


@pytest.mark.parametrize("operation", ["PURCHASE", "SALE"])
@pytest.mark.parametrize("category", ["lifecycle", "transaction", "weighing", "treatment"])
async def test_reversal_blockers_atomic_and_detailed(env, operation, category):
    ids = await prepare_sale(env)
    transaction_id = next(iter(env.transactions.committed))
    if operation == "SALE":
        transaction_id = (await sale(env, ids))["id"]
        await env.uow.commit()
    env.transactions.history.append(
        {"category": category, "id": 999, "cattle_id": ids[0], "date": date(2026, 12, 7)}
    )
    before = env.cattle.committed
    with pytest.raises(DomainError) as error:
        await reverse(env, transaction_id)
    assert error.value.code == "REVERSAL_BLOCKED"
    assert {"category": category, "id": 999} in error.value.errors
    await env.uow.rollback()
    assert env.cattle.committed == before and not env.audit.staged
    assert (await env.transactions.get(transaction_id)).state == "POSTED"


async def test_reversal_failure_rolls_back_original_cattle_events_and_replay(env):
    posted = await purchase(env)
    await env.uow.commit()

    async def fail(event):
        raise RuntimeError("audit unavailable")

    env.audit.append = fail
    with pytest.raises(RuntimeError):
        try:
            await reverse(env, posted["id"])
        finally:
            await env.uow.rollback()
    assert (await env.transactions.get(posted["id"])).state == "POSTED"
    assert all(c.status == "ON_FARM" for c in env.cattle.committed.values())
    assert not env.events.staged and not env.transactions.staged
    assert await env.idempotency.claim(1, "REVERSAL", "reversal", "new") is None


async def test_missing_reason_and_missing_transaction(env):
    posted = await purchase(env)
    await env.uow.commit()
    with pytest.raises(DomainError):
        await reverse(env, posted["id"], reason=" ")
    with pytest.raises(DomainError):
        await reverse(env, 9999)


async def test_sale_reversal_warns_on_reused_number_then_confirms_and_replays(env):
    ids = await prepare_sale(env)
    posted = await sale(env, ids)
    await env.uow.commit()
    reused = await purchase(env, key="reuse")
    await env.uow.commit()
    with pytest.raises(DomainError) as error:
        await reverse(env, posted["id"])
    assert error.value.code == "DUPLICATE_CATTLE_NUMBER_CONFIRMATION_REQUIRED"
    assert error.value.errors[0]["cattle_ids"] == [reused["items"][0]["cattle_id"]]
    await env.uow.rollback()
    assert not env.audit.staged and not env.events.staged
    assert (await env.transactions.get(posted["id"])).state == "POSTED"
    assert await env.idempotency.get(1, "REVERSAL", "reversal") is None
    result = await reverse(env, posted["id"], confirm_duplicate_numbers=True)
    await env.uow.commit()
    assert env.audit.committed[-1].new_state["duplicate_number_confirmation"]["confirmed"] is True
    assert len(await env.cattle.list_operational_by_number("A1")) == 2
    assert await reverse(env, posted["id"], confirm_duplicate_numbers=True) == result
    assert not env.audit.staged


async def test_confirmation_never_bypasses_later_history(env):
    ids = await prepare_sale(env)
    posted = await sale(env, ids)
    await env.uow.commit()
    env.transactions.history.append(
        {
            "category": "treatment",
            "id": 999,
            "cattle_id": ids[0],
            "date": date(2026, 12, 7),
        }
    )
    with pytest.raises(DomainError) as error:
        await reverse(env, posted["id"], confirm_duplicate_numbers=True)
    assert error.value.code == "REVERSAL_BLOCKED"


async def test_reversal_of_sale_with_duplicate_numbers_requires_confirmation(env):
    from decimal import Decimal

    items = [{"cattle_number": "A1", "breed_id": 1, "unit_price": Decimal("100")}] * 2
    bought = await purchase(env, items=items, confirm_duplicate_numbers=True)
    await env.uow.commit()
    ids = [i["cattle_id"] for i in bought["items"]]
    posted = await sale(env, ids)
    await env.uow.commit()
    with pytest.raises(DomainError) as error:
        await reverse(env, posted["id"])
    assert error.value.errors[0]["item_indexes"] == [0, 1]
    await env.uow.rollback()
    result = await reverse(env, posted["id"], confirm_duplicate_numbers=True)
    assert result["reversal_of_id"] == posted["id"]


async def test_purchase_weighing_history_blocks_reversal(env):
    from decimal import Decimal

    from bovis.domain.weighing import Weighing

    posted = await purchase(env)
    await env.uow.commit()
    from .test_transaction_domain import NOW

    await env.weighings.add(
        Weighing(
            id=999,
            cattle_id=posted["items"][0]["cattle_id"],
            recorded_date=date(2026, 12, 5),
            weight=Decimal("210"),
            description=None,
            actor_id=1,
            created_at=NOW,
            updated_at=NOW,
            version=1,
        )
    )
    env.weighings.commit()
    with pytest.raises(DomainError) as error:
        await reverse(env, posted["id"])
    assert {"category": "weighing", "id": 999} in error.value.errors
    assert (await env.transactions.get(posted["id"])).state == "POSTED"
