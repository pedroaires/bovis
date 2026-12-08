from datetime import date
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.dialects import postgresql

from bovis.application.queries import PagedQueries
from bovis.domain.cattle import CattleNotFoundError, CattleStatus
from bovis.domain.pagination import Pagination
from bovis.infrastructure.database.page_queries import SQLAlchemyPageReader


@pytest.mark.parametrize(
    "resource",
    [
        "users",
        "breeds",
        "medications",
        "cattle",
        "status_history",
        "weighings",
    ],
)
def test_list_queries_are_bounded_sorted_and_counted_without_a_row_limit(resource):
    reader = SQLAlchemyPageReader(Mock())
    query, count = reader.queries(resource, offset=10, limit=5, cattle_id=1)
    sql = str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "ORDER BY" in sql and "LIMIT 5 OFFSET 10" in sql
    count_sql = str(count.compile(dialect=postgresql.dialect()))
    assert "count(" in count_sql and "LIMIT" not in count_sql


def test_cattle_page_and_count_use_identical_filters():
    query, count = SQLAlchemyPageReader(Mock()).queries(
        "cattle", offset=0, limit=20, filters={"status": CattleStatus.SOLD}
    )
    for statement in (query, count):
        sql = str(
            statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
        )
        assert "cattle.status = 'SOLD'" in sql


def test_weighing_group_page_filters_one_recorded_date():
    group_date = date(2026, 1, 10)
    query, count = SQLAlchemyPageReader(Mock()).queries(
        "weighings",
        offset=0,
        limit=20,
        filters={"recorded_date": group_date},
    )
    for statement in (query, count):
        sql = str(
            statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
        )
        assert "weighings.recorded_date = '2026-01-10'" in sql
    query_sql = str(query.compile(dialect=postgresql.dialect()))
    assert "ORDER BY weighings.recorded_date DESC, weighings.id DESC" in query_sql


async def test_application_delegates_bounds_and_returns_full_metadata():
    reader = AsyncMock()
    reader.read_page.return_value = ([{"id": 21}], 32)
    queries = PagedQueries(reader, AsyncMock())
    assert await queries.list("breeds", Pagination(page=3, size=10)) == {
        "items": [{"id": 21}],
        "total": 32,
        "page": 3,
        "size": 10,
    }
    reader.read_page.assert_awaited_once_with(
        "breeds", offset=20, limit=10, cattle_id=None, filters={}
    )


async def test_unknown_cattle_history_is_not_an_empty_success():
    reader, cattle = AsyncMock(), AsyncMock()
    cattle.get.return_value = None
    with pytest.raises(CattleNotFoundError):
        await PagedQueries(reader, cattle).list("weighings", Pagination(), cattle_id=999)
    reader.read_page.assert_not_called()
