"""Unit tests for SQLAlchemy weighing repositories.

These tests use mocked async sessions so they execute without PostgreSQL.
They verify staging behavior, set-based query construction, and inspect
compiled SQL for deterministic ordering and configured bounds.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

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
