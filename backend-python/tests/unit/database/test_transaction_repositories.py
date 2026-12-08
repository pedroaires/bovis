from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import BigInteger, UniqueConstraint
from sqlalchemy.dialects.postgresql import dialect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import configure_mappers

from bovis.domain.errors import DomainError
from bovis.domain.transaction import (
    PricingModel,
    Transaction,
    TransactionItem,
    TransactionOperation,
    TransactionState,
)
from bovis.infrastructure.database import models
from bovis.infrastructure.database.cattle_repositories import cattle_lock_query
from bovis.infrastructure.database.transaction_repositories import (
    SQLAlchemyTransactionRepository,
    later_history_query,
    to_domain,
    transaction_detail_query,
    transaction_list_query,
)


def transaction():
    return Transaction.post(
        id=10,
        operation=TransactionOperation.PURCHASE,
        pricing_model=PricingModel.BY_HEAD,
        transaction_date=date(2026, 12, 1),
        adjustment=Decimal(0),
        counterparty="Farm",
        description=None,
        actor_id=1,
        created_at=datetime(2026, 12, 1),
        updated_at=datetime(2026, 12, 1),
        items=(
            TransactionItem.create(
                cattle_id=1,
                cattle_number="A1",
                breed_name="Angus",
                weight=None,
                unit_price=Decimal("100"),
                pricing_model=PricingModel.BY_HEAD,
            ),
        ),
    )


def compile_sql(query):
    return str(query.compile(dialect=dialect(), compile_kwargs={"literal_binds": True}))


def test_sorted_cattle_locks_and_transaction_locks():
    sql = compile_sql(cattle_lock_query([9, 2, 9]))
    assert "IN (2, 9)" in sql and "ORDER BY cattle.id" in sql
    assert "FOR UPDATE OF cattle" in sql
    assert "FOR UPDATE OF transactions" in compile_sql(
        transaction_detail_query(10, for_update=True)
    )


def test_history_query_includes_all_categories_and_null_transaction_events():
    sql = compile_sql(later_history_query([1, 2], date(2026, 12, 1), 10))
    for table in ("cattle_status_events", "transactions", "weighings", "treatments"):
        assert table in sql
    assert "related_transaction_id IS NULL" in sql
    assert "transactions.id != 10" in sql
    assert "DISTINCT" in sql and "ORDER BY" in sql


def test_list_is_bounded_and_does_not_load_item_histories():
    sql = compile_sql(transaction_list_query(offset=20, limit=10))
    assert "ORDER BY transactions.transaction_date DESC, transactions.id DESC" in sql
    assert "LIMIT 10 OFFSET 20" in sql
    assert "transaction_items" not in sql


def test_bigint_ids_foreign_keys_and_commercial_uniqueness():
    configure_mappers()
    for table in models.metadata.tables.values():
        assert isinstance(table.c.id.type, BigInteger)
        for column in table.c:
            if column.foreign_keys:
                assert isinstance(column.type, BigInteger)
    constraints = models.TransactionItem.__table__.constraints
    assert any(
        isinstance(c, UniqueConstraint) and set(c.columns.keys()) == {"transaction_id", "cattle_id"}
        for c in constraints
    )
    assert models.Transaction.__mapper__.version_id_col is models.Transaction.__table__.c.version


async def test_roundtrip_and_reversal_save_preserve_original_items():
    session = AsyncMock(spec=AsyncSession)
    session.get.return_value = None
    repo = SQLAlchemyTransactionRepository(session)
    posted = transaction()
    await repo.save(posted)
    record = session.add.call_args.args[0]
    assert to_domain(record) == posted
    original_items = record.items
    session.get.return_value = record
    await repo.save(replace(posted, state=TransactionState.REVERSED, version=2))
    assert record.state == "REVERSED" and record.items is original_items
    with pytest.raises(DomainError):
        await repo.save(replace(posted, transaction_date=date(2026, 11, 1)))
    session.commit.assert_not_called()


async def test_detail_returns_linked_reversal_and_all_snapshots():
    session = AsyncMock(spec=AsyncSession)
    session.get.return_value = None
    repo = SQLAlchemyTransactionRepository(session)
    await repo.save(transaction())
    record = session.add.call_args.args[0]
    result = MagicMock()
    result.scalar_one_or_none.return_value = record
    session.execute.return_value = result
    session.scalar.return_value = 20
    loaded = await repo.get(10)
    assert loaded.reversal_id == 20 and loaded.items == transaction().items
