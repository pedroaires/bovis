from datetime import date
from decimal import Decimal

import pytest

from bovis.domain.errors import DomainError

from .test_purchase import purchase


@pytest.mark.parametrize("batch", [False, True])
async def test_purchase_confirmation_warning_audit_and_replay(env, batch):
    first = await purchase(env)
    await env.uow.commit()
    existing_id = first["items"][0]["cattle_id"]
    items = [{"cattle_number": "A1", "breed_id": 1, "unit_price": Decimal("100")}]
    if batch:
        items.append(dict(items[0]))
    with pytest.raises(DomainError) as error:
        await purchase(env, key="duplicates", items=items)
    assert error.value.code == "DUPLICATE_CATTLE_NUMBER_CONFIRMATION_REQUIRED"
    assert error.value.errors == [
        {
            "cattle_number": "A1",
            "cattle_ids": [existing_id],
            "item_indexes": list(range(len(items))),
        }
    ]
    await env.uow.rollback()
    assert not env.audit.staged and not env.cattle.staged and not env.events.staged
    assert await env.idempotency.get(1, "PURCHASE", "duplicates") is None
    posted = await purchase(env, key="duplicates", items=items, confirm_duplicate_numbers=True)
    await env.uow.commit()
    ids = [i["cattle_id"] for i in posted["items"]]
    assert len(set(ids)) == len(items) and existing_id not in ids
    evidence = env.audit.committed[-1].new_state["duplicate_number_confirmation"]
    assert evidence["duplicates"] == error.value.errors and evidence["confirmed"] is True
    assert (
        await purchase(env, key="duplicates", items=items, confirm_duplicate_numbers=True) == posted
    )
    assert not env.audit.staged and not env.weighings.committed
    with pytest.raises(DomainError):
        await purchase(env, key="duplicates", items=items, confirm_duplicate_numbers=False)
    with pytest.raises(DomainError) as all_matches:
        await purchase(env, key="more", items=items)
    assert all_matches.value.errors[0]["cattle_ids"] == sorted([existing_id, *ids])


async def test_batch_duplicates_without_existing_cattle_and_validation(env):
    items = [{"cattle_number": "A1", "breed_id": 1, "unit_price": Decimal("100")}] * 2
    with pytest.raises(DomainError) as error:
        await purchase(env, items=items)
    assert error.value.errors[0]["cattle_ids"] == []
    await env.uow.rollback()
    with pytest.raises(DomainError):
        await purchase(
            env, items=items, confirm_duplicate_numbers=True, transaction_date=date(2027, 1, 1)
        )
    await env.uow.rollback()
    assert not env.transactions.committed and not env.cattle.staged
    posted = await purchase(env, items=items, confirm_duplicate_numbers=True)
    assert len({i["cattle_id"] for i in posted["items"]}) == 2


async def test_confirmed_duplicate_failure_rolls_back_audit_and_idempotency(env):
    await purchase(env)
    await env.uow.commit()

    async def fail(event):
        raise RuntimeError("audit unavailable")

    env.audit.append = fail
    with pytest.raises(RuntimeError):
        try:
            await purchase(env, key="confirmed", confirm_duplicate_numbers=True)
        finally:
            await env.uow.rollback()
    assert len(env.cattle.committed) == 1 and len(env.transactions.committed) == 1
    assert not env.events.staged and not env.audit.staged
    assert await env.idempotency.get(1, "PURCHASE", "confirmed") is None
