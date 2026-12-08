"""SQLAlchemy-backed weighing repositories and set-based query builders.

Repositories stage changes through the shared async session and never commit
independently. Report queries load bounded sets in single statements without
per-cattle query growth.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.ports import Weighing, WeighingRepository
from bovis.domain.primitives import quantize
from bovis.infrastructure.database.models import Weighing as WeighingORM


class SQLAlchemyWeighingRepository(WeighingRepository):
    """SQLAlchemy implementation of the weighing repository port."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize with the shared async session."""
        self._session = session

    def grouped_summary_queries(self, *, offset: int, limit: int) -> tuple[Any, Any]:
        groups = (
            select(
                WeighingORM.recorded_date.label("date"),
                func.count(WeighingORM.id).label("count"),
                func.avg(WeighingORM.weight).label("average_weight"),
            )
            .group_by(WeighingORM.recorded_date)
            .order_by(WeighingORM.recorded_date.desc())
            .offset(offset)
            .limit(limit)
        )
        count = select(func.count(WeighingORM.recorded_date.distinct()))
        return groups, count

    async def grouped_summary_page(
        self, *, offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]:
        query, count = self.grouped_summary_queries(offset=offset, limit=limit)
        rows = await self._session.execute(query)
        items = [
            {
                "date": row["date"].isoformat(),
                "count": row["count"],
                "average_weight": quantize(Decimal(row["average_weight"])),
            }
            for row in rows.mappings()
        ]
        total = await self._session.scalar(count)
        return items, int(total or 0)

    async def get(self, weighing_id: int) -> Weighing | None:
        """Return the weighing with the given permanent identifier."""
        return await self._session.get(WeighingORM, weighing_id)

    async def add(self, weighing: Weighing) -> None:
        """Stage a weighing for insertion on the next flush/commit.

        When a domain ``Weighing`` is supplied, it is converted to the ORM
        model before staging.
        """
        if isinstance(weighing, WeighingORM):
            self._session.add(weighing)
            return
        orm_weighing = WeighingORM(
            id=weighing.id,
            cattle_id=weighing.cattle_id,
            weight=weighing.weight,
            recorded_date=weighing.recorded_date,
            description=weighing.description,
            actor_id=weighing.actor_id,
            created_at=weighing.created_at,
            updated_at=weighing.updated_at,
            version=weighing.version,
        )
        self._session.add(orm_weighing)

    async def delete(self, weighing_id: int) -> None:
        """Mark a weighing row for deletion on the next flush/commit."""
        weighing = await self._session.get(WeighingORM, weighing_id)
        if weighing is not None:
            await self._session.delete(weighing)

    async def get_by_cattle_and_date(self, cattle_id: int, recorded_date: date) -> Weighing | None:
        """Return the weighing for one cattle and calendar date, if any."""
        result = await self._session.execute(
            select(WeighingORM)
            .where(WeighingORM.cattle_id == cattle_id)
            .where(WeighingORM.recorded_date == recorded_date),
        )
        return result.scalar_one_or_none()

    async def list_by_cattle(self, cattle_id: int) -> list[Weighing]:
        """Return all weighings for one cattle ordered by date and identifier."""
        result = await self._session.execute(
            select(WeighingORM)
            .where(WeighingORM.cattle_id == cattle_id)
            .order_by(WeighingORM.recorded_date, WeighingORM.id),
        )
        return list(result.scalars().all())

    async def list_by_date(self, recorded_date: date) -> list[Weighing]:
        """Return all weighings on one date ordered by cattle identifier."""
        result = await self._session.execute(
            select(WeighingORM)
            .where(WeighingORM.recorded_date == recorded_date)
            .order_by(WeighingORM.cattle_id),
        )
        return list(result.scalars().all())

    def matrix_query(
        self,
        cattle_ids: Sequence[int],
        dates: Sequence[date],
        limit: int,
    ) -> Select[WeighingORM]:
        """Return the bounded set-based matrix query builder.

        Loads every weighing for the selected cattle and dates in one
        statement with deterministic ordering.
        """
        return (
            select(WeighingORM)
            .where(WeighingORM.cattle_id.in_(cattle_ids))
            .where(WeighingORM.recorded_date.in_(dates))
            .order_by(WeighingORM.cattle_id, WeighingORM.recorded_date)
            .limit(limit)
        )

    def herd_summary_query(self, limit: int) -> Select[WeighingORM]:
        """Return the bounded set-based latest-per-cattle query builder."""
        latest_subquery = (
            select(
                WeighingORM.cattle_id,
                func.max(WeighingORM.recorded_date).label("max_date"),
            )
            .group_by(WeighingORM.cattle_id)
            .subquery()
        )
        return (
            select(WeighingORM)
            .join(
                latest_subquery,
                (WeighingORM.cattle_id == latest_subquery.c.cattle_id)
                & (WeighingORM.recorded_date == latest_subquery.c.max_date),
            )
            .order_by(WeighingORM.cattle_id, WeighingORM.id)
            .limit(limit)
        )

    async def list_by_cattle_ids_and_dates(
        self,
        cattle_ids: Sequence[int],
        dates: Sequence[date],
    ) -> list[Weighing]:
        """Return weighings for the given cattle and dates in one query."""
        limit = max(len(cattle_ids) * len(dates), 1)
        result = await self._session.execute(self.matrix_query(cattle_ids, dates, limit=limit))
        return list(cast("list[Weighing]", result.scalars().all()))

    async def list_latest_per_cattle(self) -> list[Weighing]:
        """Return one latest weighing per cattle using a set-based query."""
        result = await self._session.execute(self.herd_summary_query(limit=10000))
        return list(cast("list[Weighing]", result.scalars().all()))

    async def list_previous_per_cattle(self) -> list[Weighing]:
        """Return one second-latest weighing per cattle using a set-based query."""
        distinct_dates_subquery = (
            select(
                WeighingORM.cattle_id,
                WeighingORM.recorded_date,
                func.row_number()
                .over(partition_by=WeighingORM.cattle_id, order_by=WeighingORM.recorded_date.desc())
                .label("recency"),
            )
            .distinct()
            .subquery()
        )
        second_latest = (
            select(distinct_dates_subquery).where(distinct_dates_subquery.c.recency == 2).subquery()
        )
        result = await self._session.execute(
            select(WeighingORM)
            .join(
                second_latest,
                (WeighingORM.cattle_id == second_latest.c.cattle_id)
                & (WeighingORM.recorded_date == second_latest.c.recorded_date),
            )
            .order_by(WeighingORM.cattle_id),
        )
        return list(result.scalars().all())

    async def list_all(self, limit: int) -> list[Weighing]:
        """Return up to ``limit`` weighings ordered by date and identifier."""
        result = await self._session.execute(
            select(WeighingORM).order_by(WeighingORM.recorded_date, WeighingORM.id).limit(limit),
        )
        return list(result.scalars().all())


__all__ = ["SQLAlchemyWeighingRepository"]
