"""Unit tests for SQLAlchemy cattle repositories.

These tests use mocked async sessions so they execute without PostgreSQL.
They verify staging behavior, deterministic search projections, and inspect
compiled SQL from representative query builders.
"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.domain.cattle import Breed, CattleOrigin, CattleStatus
from bovis.infrastructure.database.cattle_repositories import (
    SQLAlchemyBreedRepository,
    SQLAlchemyCattleRepository,
    SQLAlchemyCattleStatusEventRepository,
    cattle_lock_query,
)
from bovis.infrastructure.database.models import Breed as BreedORM
from bovis.infrastructure.database.models import Cattle as CattleORM


def _compile(statement: object) -> str:
    """Compile a statement to PostgreSQL SQL text with literal values inlined."""
    return str(
        statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}),
    )


class TestSQLAlchemyBreedRepository:
    """Breed repositories stage through the session without committing."""

    async def test_add_stages_orm_breed(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        repo = SQLAlchemyBreedRepository(session)
        breed = Breed(
            id=1,
            name="nelore",
            display_name="Nelore",
            created_at=datetime(2026, 1, 15),
            updated_at=datetime(2026, 1, 15),
        )
        await repo.add(breed)
        session.add.assert_called_once()
        staged = session.add.call_args.args[0]
        assert isinstance(staged, BreedORM) and staged is not breed
        assert staged.id == breed.id and staged.display_name == breed.display_name
        session.commit.assert_not_called()

    async def test_delete_stages_row_deletion(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        breed = BreedORM(
            id=1,
            name="nelore",
            display_name="Nelore",
            created_at=datetime(2026, 1, 15),
            updated_at=datetime(2026, 1, 15),
        )
        session.get.return_value = breed
        repo = SQLAlchemyBreedRepository(session)
        await repo.delete(1)
        session.delete.assert_awaited_once_with(breed)
        session.commit.assert_not_called()


class TestSQLAlchemyCattleSearch:
    """Search projections compile deterministic bounded SQL."""

    def test_operational_number_lookup_returns_all_matches(self) -> None:
        repo = SQLAlchemyCattleRepository(AsyncMock(spec=AsyncSession))
        sql = _compile(repo.operational_number_query(" A1 "))
        assert "cattle.cattle_number = 'A1'" in sql
        assert "cattle.status = 'ON_FARM'" in sql and "cattle.archived_at IS NULL" in sql
        assert "ORDER BY cattle.id" in sql and "LIMIT" not in sql

    async def test_search_sql_has_deterministic_ordering(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result_mock = MagicMock()
        result_mock.scalars.return_value.all.return_value = []
        session.execute.return_value = result_mock
        repo = SQLAlchemyCattleRepository(session)

        await repo.search()

        statement = session.execute.await_args.args[0]
        sql = _compile(statement)
        assert "ORDER BY cattle.id" in sql

    async def test_search_sql_applies_number_filter(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result_mock = MagicMock()
        result_mock.scalars.return_value.all.return_value = []
        session.execute.return_value = result_mock
        repo = SQLAlchemyCattleRepository(session)

        await repo.search(cattle_number="C001")

        statement = session.execute.await_args.args[0]
        sql = _compile(statement)
        assert "cattle.cattle_number = 'C001'" in sql

    async def test_search_sql_applies_status_and_origin_filters(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result_mock = MagicMock()
        result_mock.scalars.return_value.all.return_value = []
        session.execute.return_value = result_mock
        repo = SQLAlchemyCattleRepository(session)

        await repo.search(status=CattleStatus.ON_FARM, origin=CattleOrigin.PURCHASE)

        statement = session.execute.await_args.args[0]
        sql = _compile(statement)
        assert "cattle.status = 'ON_FARM'" in sql
        assert "cattle.origin = 'PURCHASE'" in sql

    async def test_search_sql_applies_archival_filter(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result_mock = MagicMock()
        result_mock.scalars.return_value.all.return_value = []
        session.execute.return_value = result_mock
        repo = SQLAlchemyCattleRepository(session)

        await repo.search(archived=False)

        statement = session.execute.await_args.args[0]
        sql = _compile(statement)
        assert "cattle.archived_at IS NULL" in sql

    async def test_operational_number_lookup_filters_unarchived_on_farm(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result_mock = MagicMock()
        result_mock.scalar_one_or_none.return_value = None
        session.execute.return_value = result_mock
        repo = SQLAlchemyCattleRepository(session)

        await repo.get_by_number_and_operational("C001")

        statement = session.execute.await_args.args[0]
        sql = _compile(statement)
        assert "cattle.cattle_number" in sql
        assert "ON_FARM" in sql
        assert "cattle.archived_at IS NULL" in sql

    async def test_count_by_breed_uses_scalar_count(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result_mock = MagicMock()
        result_mock.scalar_one.return_value = 3
        session.execute.return_value = result_mock
        repo = SQLAlchemyCattleRepository(session)

        count = await repo.count_by_breed_id(7)

        assert count == 3
        session.execute.assert_awaited_once()
        result_mock.scalar_one.assert_called_once_with()
        statement = session.execute.await_args.args[0]
        sql = _compile(statement)
        assert "count(*)" in sql
        assert "FROM cattle" in sql
        assert "WHERE cattle.breed_id = 7" in sql
        assert "LIMIT" not in sql and "OFFSET" not in sql

    async def test_batch_lookup_executes_once_and_returns_every_match(self) -> None:
        from datetime import date

        session = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        rows = [
            CattleORM(
                id=identifier,
                cattle_number=number,
                breed_id=1,
                origin="DIRECT_REGISTRATION",
                registration_date=date(2026, 1, 1),
                status="ON_FARM",
                created_at=datetime(2026, 1, 1),
                updated_at=datetime(2026, 1, 1),
                version=1,
            )
            for identifier, number in [(1, "A1"), (2, "B1"), (3, "A1")]
        ]
        result.scalars.return_value.all.return_value = rows
        session.execute.return_value = result
        repo = SQLAlchemyCattleRepository(session)
        grouped = await repo.list_operational_by_numbers([" A1 ", "B1", "A1"])
        assert {number: [c.id for c in cattle] for number, cattle in grouped.items()} == {
            "A1": [1, 3],
            "B1": [2],
        }
        session.execute.assert_awaited_once()
        sql = _compile(session.execute.await_args.args[0])
        assert "cattle.cattle_number IN ('A1', 'B1')" in sql
        assert "cattle.status = 'ON_FARM'" in sql and "cattle.archived_at IS NULL" in sql
        assert "ORDER BY cattle.id" in sql and "LIMIT" not in sql

    async def test_empty_batch_needs_no_query(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        assert await SQLAlchemyCattleRepository(session).list_operational_by_numbers([]) == {}
        session.execute.assert_not_awaited()


class TestSQLAlchemyStatusEventRepository:
    """Status event repositories order history deterministically."""

    async def test_list_by_cattle_orders_by_date_then_id(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result_mock = MagicMock()
        result_mock.scalars.return_value.all.return_value = []
        session.execute.return_value = result_mock
        repo = SQLAlchemyCattleStatusEventRepository(session)

        await repo.list_by_cattle(5)

        statement = session.execute.await_args.args[0]
        sql = _compile(statement)
        assert "WHERE cattle_status_events.cattle_id = 5" in sql
        assert "ORDER BY cattle_status_events.effective_date, cattle_status_events.id" in sql


def test_cattle_locks_are_sorted_unique_and_refresh_existing_rows() -> None:
    query = cattle_lock_query([3, 1, 3, 2])
    sql = _compile(query)
    assert "cattle.id IN (1, 2, 3)" in sql
    assert "ORDER BY cattle.id" in sql
    assert "FOR UPDATE OF cattle" in sql
    assert query.get_execution_options()["populate_existing"] is True
