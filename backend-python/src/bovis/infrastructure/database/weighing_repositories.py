"""SQLAlchemy-backed weighing repositories and set-based query builders.

Repositories stage changes through the shared async session and never commit
independently. Report queries load bounded sets in single statements without
per-cattle query growth.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from bovis.application.ports import WeighingRepository
from bovis.domain.cattle import StaleVersionError
from bovis.domain.primitives import quantize
from bovis.domain.weighing import Weighing
from bovis.infrastructure.database.models import Weighing as WeighingORM
from bovis.infrastructure.database.weighing_mappers import weighing_to_domain, weighing_to_orm


class SQLAlchemyWeighingRepository(WeighingRepository):
    """SQLAlchemy implementation of the weighing repository port."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize with the shared async session."""
        self._session = session
        self._loaded: dict[int, tuple[Weighing, WeighingORM, int]] = {}

    def _domain(self, row: WeighingORM) -> Weighing:
        entity = weighing_to_domain(row)
        self._loaded[id(entity)] = (entity, row, row.version)
        return entity

    async def save(self, weighing: Weighing) -> None:
        loaded = self._loaded.get(id(weighing))
        row = loaded[1] if loaded else await self._session.get(WeighingORM, weighing.id)
        expected = loaded[2] if loaded else weighing.version - 1
        if row is None or row.version != expected or weighing.version < expected:
            raise StaleVersionError("stale version")
        row.weight = weighing.weight
        row.recorded_date = weighing.recorded_date
        row.description = weighing.description
        row.updated_at = weighing.updated_at
        row.version = weighing.version
        self._loaded[id(weighing)] = (weighing, row, weighing.version)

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
        row = await self._session.get(WeighingORM, weighing_id)
        return self._domain(row) if row is not None else None

    async def add(self, weighing: Weighing) -> None:
        """Stage a weighing for insertion on the next flush/commit.

        When a domain ``Weighing`` is supplied, it is converted to the ORM
        model before staging.
        """
        row = weighing_to_orm(weighing)
        self._session.add(row)
        self._loaded[id(weighing)] = (weighing, row, weighing.version)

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
        row = result.scalar_one_or_none()
        return self._domain(row) if row is not None else None

    async def list_by_cattle(self, cattle_id: int) -> list[Weighing]:
        """Return all weighings for one cattle ordered by date and identifier."""
        result = await self._session.execute(
            select(WeighingORM)
            .where(WeighingORM.cattle_id == cattle_id)
            .order_by(WeighingORM.recorded_date, WeighingORM.id),
        )
        return [self._domain(row) for row in result.scalars().all()]

    def recent_query(self, cattle_id: int, *, limit: int) -> Select[WeighingORM]:
        return (
            select(WeighingORM)
            .where(WeighingORM.cattle_id == cattle_id)
            .order_by(WeighingORM.recorded_date.desc(), WeighingORM.id.desc())
            .limit(limit)
        )

    async def get_latest_by_cattle(self, cattle_id: int) -> Weighing | None:
        result = await self._session.execute(self.recent_query(cattle_id, limit=1))
        row = result.scalar_one_or_none()
        return self._domain(row) if row is not None else None

    async def list_latest_two_by_cattle(self, cattle_id: int) -> list[Weighing]:
        result = await self._session.execute(self.recent_query(cattle_id, limit=2))
        return [self._domain(row) for row in result.scalars().all()]

    async def count_by_cattle(self, cattle_id: int) -> int:
        total = await self._session.scalar(
            select(func.count()).select_from(WeighingORM)
            .where(WeighingORM.cattle_id == cattle_id)
        )
        return int(total or 0)

    def herd_summary_page_queries(self, *, offset: int, limit: int) -> tuple[Any, Any]:
        # Page identifiers before reading histories. A global window over all
        # weighings would still rank the entire herd for every small page.
        page = (
            select(WeighingORM.cattle_id)
            .distinct()
            .order_by(WeighingORM.cattle_id)
            .offset(offset)
            .limit(limit)
            .subquery("measured_page")
        )
        recent = (
            select(WeighingORM)
            .where(WeighingORM.cattle_id == page.c.cattle_id)
            .order_by(WeighingORM.recorded_date.desc(), WeighingORM.id.desc())
            .limit(2)
            .correlate(page)
            .lateral("recent")
        )
        weighing = aliased(WeighingORM, recent)
        query = (
            select(weighing)
            .select_from(page)
            .join(recent, true())
            .order_by(
                page.c.cattle_id, weighing.recorded_date.desc(), weighing.id.desc()
            )
        )
        count = select(func.count(WeighingORM.cattle_id.distinct()))
        return query, count

    async def herd_summary_page(
        self, *, offset: int, limit: int
    ) -> tuple[list[tuple[Weighing, Weighing | None]], int]:
        query, count = self.herd_summary_page_queries(offset=offset, limit=limit)
        result = await self._session.execute(query)
        grouped: dict[int, list[Weighing]] = {}
        for row in result.scalars().all():
            grouped.setdefault(row.cattle_id, []).append(self._domain(row))
        items = [
            (recent[0], recent[1] if len(recent) > 1 else None)
            for recent in grouped.values()
        ]
        total = await self._session.scalar(count)
        return items, int(total or 0)

    async def list_by_date(self, recorded_date: date) -> list[Weighing]:
        """Return all weighings on one date ordered by cattle identifier."""
        result = await self._session.execute(
            select(WeighingORM)
            .where(WeighingORM.recorded_date == recorded_date)
            .order_by(WeighingORM.cattle_id),
        )
        return [self._domain(row) for row in result.scalars().all()]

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
        return [self._domain(row) for row in result.scalars().all()]

    async def list_latest_per_cattle(self) -> list[Weighing]:
        """Return one latest weighing per cattle using a set-based query."""
        result = await self._session.execute(self.herd_summary_query(limit=10000))
        return [self._domain(row) for row in result.scalars().all()]

    async def list_all(self, limit: int) -> list[Weighing]:
        """Return up to ``limit`` weighings ordered by date and identifier."""
        result = await self._session.execute(
            select(WeighingORM).order_by(WeighingORM.recorded_date, WeighingORM.id).limit(limit),
        )
        return [self._domain(row) for row in result.scalars().all()]


__all__ = ["SQLAlchemyWeighingRepository"]
