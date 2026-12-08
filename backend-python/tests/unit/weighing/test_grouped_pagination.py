"""Complete daily aggregates must precede paging; no database or HTTP needed."""

from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest
from sqlalchemy.dialects import postgresql

from bovis.application.weighing import GetGroupedSummaries
from bovis.domain.weighing import Weighing
from bovis.infrastructure.database.weighing_repositories import SQLAlchemyWeighingRepository
from bovis.infrastructure.fakes.weighing import InMemoryWeighingRepository


async def seed(repo, day, count, weight, start):
    now = datetime(2026, 1, 30, tzinfo=UTC)
    for index in range(count):
        await repo.add(
            Weighing(
                id=start + index,
                cattle_id=start + index,
                recorded_date=day,
                version=1,
                weight=Decimal(weight),
                actor_id=1,
                created_at=now,
                updated_at=now,
            )
        )


async def test_complete_large_groups_are_aggregated_before_pagination():
    repo = InMemoryWeighingRepository()
    await seed(repo, date(2026, 1, 1), 4000, "300", 1)
    await seed(repo, date(2026, 1, 2), 2000, "400", 4001)
    await seed(repo, date(2026, 1, 2), 1000, "700", 6001)
    handler = GetGroupedSummaries(repo)
    first = await handler(page=1, size=1)
    assert first == {
        "items": [{"date": "2026-01-02", "count": 3000, "average_weight": Decimal("500.00")}],
        "total": 2,
        "page": 1,
        "size": 1,
    }
    second = await handler(page=2, size=1)
    assert second["items"][0]["date"] == "2026-01-01"
    assert second["items"][0]["count"] == 4000
    assert second["total"] == 2
    assert await handler(page=3, size=1) == {
        "items": [],
        "total": 2,
        "page": 3,
        "size": 1,
    }


async def test_empty_groups_and_configured_page_cap():
    handler = GetGroupedSummaries(InMemoryWeighingRepository(), max_size=5)
    assert await handler(size=20) == {"items": [], "total": 0, "page": 1, "size": 5}


@pytest.mark.parametrize("page,size", [(0, 1), (1, 0)])
async def test_invalid_pagination_is_rejected(page, size):
    from bovis.domain.errors import ValidationError

    with pytest.raises(ValidationError):
        await GetGroupedSummaries(InMemoryWeighingRepository())(page=page, size=size)


def test_compiled_group_query_paginates_groups_and_counts_all_dates():
    repo = SQLAlchemyWeighingRepository(Mock())
    query, count = repo.grouped_summary_queries(offset=5, limit=5)
    sql = str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "count(weighings.id)" in sql
    assert "avg(weighings.weight)" in sql
    assert sql.index("GROUP BY") < sql.index("LIMIT 5")
    assert "ORDER BY weighings.recorded_date DESC" in sql
    assert "OFFSET 5" in sql
    count_sql = str(count.compile(dialect=postgresql.dialect()))
    assert "count(DISTINCT weighings.recorded_date)" in count_sql
    assert "LIMIT" not in count_sql
