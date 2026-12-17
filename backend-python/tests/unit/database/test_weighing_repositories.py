"""Unit tests for SQLAlchemy weighing repositories.

These tests use mocked async sessions so they execute without PostgreSQL.
They verify staging behavior, set-based query construction, and inspect
compiled SQL for deterministic ordering and configured bounds.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.infrastructure.database.models import Weighing as WeighingORM
from bovis.infrastructure.database.weighing_mappers import weighing_to_domain
from bovis.infrastructure.database.weighing_repositories import (
    SQLAlchemyWeighingRepository,
)


def _compile(statement: object) -> str:
    """Compile a statement to PostgreSQL SQL text with literal values inlined."""
    return str(
        statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}),
    )


def _orm_weighing(weighing_id: int = 1) -> WeighingORM:
    return WeighingORM(
        id=weighing_id,
        cattle_id=100,
        weight=Decimal("320.50"),
        recorded_date=date(2026, 1, 10),
        actor_id=10,
        created_at=datetime(2026, 1, 10, 9, 0),
        updated_at=datetime(2026, 1, 10, 9, 0),
        version=1,
    )


class TestSQLAlchemyWeighingRepository:
    """Weighing repositories stage through the session without committing."""

    async def test_add_stages_orm_weighing(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        repo = SQLAlchemyWeighingRepository(session)
        weighing = weighing_to_domain(_orm_weighing())
        await repo.add(weighing)
        session.add.assert_called_once()
        staged = session.add.call_args.args[0]
        assert isinstance(staged, WeighingORM) and staged is not weighing
        assert weighing_to_domain(staged) == weighing
        session.commit.assert_not_called()

    async def test_delete_stages_row_deletion(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        weighing = _orm_weighing()
        session.get.return_value = weighing
        repo = SQLAlchemyWeighingRepository(session)
        await repo.delete(1)
        session.delete.assert_awaited_once_with(weighing)
        session.commit.assert_not_called()


class TestSetBasedQueries:
    """Report queries load bounded sets with deterministic ordering."""

    def test_matrix_query_orders_and_bounds(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        repo = SQLAlchemyWeighingRepository(session)
        query = repo.matrix_query(
            [100, 101],
            [date(2026, 1, 5), date(2026, 1, 20)],
            limit=50,
        )
        sql = _compile(query)
        assert "weighings.cattle_id IN" in sql
        assert "weighings.recorded_date IN" in sql
        assert "ORDER BY weighings.cattle_id, weighings.recorded_date" in sql
        assert "LIMIT 50" in sql

    def test_herd_summary_query_uses_max_date_join(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        repo = SQLAlchemyWeighingRepository(session)
        query = repo.herd_summary_query(limit=25)
        sql = _compile(query)
        assert "max(weighings.recorded_date)" in sql
        assert "GROUP BY weighings.cattle_id" in sql
        assert "LIMIT 25" in sql

    async def test_list_by_cattle_orders_by_date_and_id(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result_mock = MagicMock()
        result_mock.scalars.return_value.all.return_value = []
        session.execute.return_value = result_mock
        repo = SQLAlchemyWeighingRepository(session)

        await repo.list_by_cattle(100)

        statement = session.execute.await_args.args[0]
        sql = _compile(statement)
        assert "ORDER BY weighings.recorded_date, weighings.id" in sql

    async def test_list_by_date_orders_by_cattle(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result_mock = MagicMock()
        result_mock.scalars.return_value.all.return_value = []
        session.execute.return_value = result_mock
        repo = SQLAlchemyWeighingRepository(session)

        await repo.list_by_date(date(2026, 1, 10))

        statement = session.execute.await_args.args[0]
        sql = _compile(statement)
        assert "ORDER BY weighings.cattle_id" in sql

    @pytest.mark.parametrize("limit", [1, 2])
    def test_recent_query_bounds_rows_and_orders_newest_first(self, limit: int) -> None:
        repo = SQLAlchemyWeighingRepository(AsyncMock(spec=AsyncSession))
        sql = _compile(repo.recent_query(100, limit=limit))
        assert "weighings.cattle_id = 100" in sql
        assert "ORDER BY weighings.recorded_date DESC, weighings.id DESC" in sql
        assert f"LIMIT {limit}" in sql

    async def test_latest_and_latest_two_execute_bounded_queries(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        result.scalar_one_or_none.return_value = _orm_weighing()
        result.scalars.return_value.all.return_value = [_orm_weighing()]
        session.execute.return_value = result
        repo = SQLAlchemyWeighingRepository(session)
        assert (await repo.get_latest_by_cattle(100)).id == 1
        assert "LIMIT 1" in _compile(session.execute.await_args.args[0])
        assert len(await repo.list_latest_two_by_cattle(100)) == 1
        assert "LIMIT 2" in _compile(session.execute.await_args.args[0])
        result.scalar_one_or_none.return_value = None
        assert await repo.get_latest_by_cattle(100) is None

    async def test_measurement_count_uses_scalar_aggregate(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        session.scalar.return_value = 500
        repo = SQLAlchemyWeighingRepository(session)
        assert await repo.count_by_cattle(100) == 500
        sql = _compile(session.scalar.await_args.args[0])
        assert "count(*)" in sql and "weighings.cattle_id = 100" in sql
        session.execute.assert_not_awaited()

    def test_herd_page_limits_ids_before_reading_latest_two(self) -> None:
        repo = SQLAlchemyWeighingRepository(AsyncMock(spec=AsyncSession))
        query, count = repo.herd_summary_page_queries(offset=10000, limit=25)
        sql = _compile(query)
        assert "SELECT DISTINCT weighings.cattle_id" in sql
        assert "LIMIT 25 OFFSET 10000" in sql
        assert "JOIN LATERAL" in sql and "LIMIT 2" in sql
        assert "weighings.cattle_id = measured_page.cattle_id" in sql
        assert "ORDER BY measured_page.cattle_id, recent.recorded_date DESC, recent.id DESC" in sql
        assert "row_number" not in sql
        count_sql = _compile(count)
        assert "count(DISTINCT weighings.cattle_id)" in count_sql
        assert "LIMIT" not in count_sql and "OFFSET" not in count_sql

    async def test_herd_page_groups_only_returned_rows_and_keeps_complete_total(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        latest, previous, single = (_orm_weighing(i) for i in [3, 2, 4])
        latest.recorded_date = date(2026, 1, 20)
        single.cattle_id = 200
        result = MagicMock()
        result.scalars.return_value.all.return_value = [latest, previous, single]
        session.execute.return_value = result
        session.scalar.return_value = 10002
        repo = SQLAlchemyWeighingRepository(session)
        items, total = await repo.herd_summary_page(offset=10000, limit=2)
        assert total == 10002
        assert [(a.id, b.id if b else None) for a, b in items] == [(3, 2), (4, None)]
        session.execute.assert_awaited_once()
        session.scalar.assert_awaited_once()
        result.scalars.return_value.all.return_value = []
        assert await repo.herd_summary_page(offset=10002, limit=2) == ([], 10002)
