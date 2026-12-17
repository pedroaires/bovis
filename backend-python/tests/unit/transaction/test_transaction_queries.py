import pytest

from bovis.application.transaction import TransactionQueries
from bovis.domain.errors import DomainError
from bovis.domain.transaction import TransactionOperation

from .test_purchase import purchase


async def test_detail_and_stable_bounded_summary_pages(env):
    first = await purchase(env)
    second = await purchase(env, key="second", confirm_duplicate_numbers=True)
    await env.uow.commit()
    queries = TransactionQueries(env.transactions, max_page_size=1)
    assert await queries.detail(first["id"]) == first
    page = await queries.list(size=999, operation=TransactionOperation.PURCHASE)
    assert page["total"] == 2 and page["size"] == 1
    assert page["items"][0]["id"] == second["id"] and "items" not in page["items"][0]
    assert (await queries.list(page=2, size=1))["items"][0]["id"] == first["id"]
    with pytest.raises(DomainError):
        await queries.detail(9999)
    with pytest.raises(DomainError):
        await queries.list(page=0)


async def test_counterparty_only_metadata_keeps_description(env):
    original = await purchase(env, description="Keep this")
    await env.uow.commit()
    from .test_purchase import CONTEXT

    corrected = await env.commands.correct_metadata(
        CONTEXT,
        transaction_id=original["id"],
        version=1,
        counterparty="Correction",
        description=None,
        update_description=False,
    )
    assert corrected["description"] == original["description"]
