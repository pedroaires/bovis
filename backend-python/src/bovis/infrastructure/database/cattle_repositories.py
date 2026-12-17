"""SQLAlchemy-backed cattle registry repositories.

Repositories stage changes through the shared async session and never commit
independently. Commit ownership lives exclusively in the unit of work.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.ports import BreedRepository, CattleRepository, CattleStatusEventRepository
from bovis.domain.cattle import (
    Breed,
    Cattle,
    CattleOrigin,
    CattleStatus,
    CattleStatusEvent,
    StaleVersionError,
)
from bovis.infrastructure.database.cattle_mappers import (
    breed_to_domain,
    breed_to_orm,
    cattle_to_domain,
    cattle_to_orm,
    event_to_domain,
    event_to_orm,
)
from bovis.infrastructure.database.models import Breed as BreedORM
from bovis.infrastructure.database.models import Cattle as CattleORM
from bovis.infrastructure.database.models import CattleStatusEvent as CattleStatusEventORM


class SQLAlchemyBreedRepository(BreedRepository):
    """SQLAlchemy implementation of the breed repository port."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize with the shared async session."""
        self._session = session

    async def get(self, breed_id: int) -> Breed | None:
        """Return the breed with the given permanent identifier."""
        row = await self._session.get(BreedORM, breed_id)
        return breed_to_domain(row) if row is not None else None

    async def get_by_name(self, name: str) -> Breed | None:
        """Return the breed with the given normalized name, if any."""
        result = await self._session.execute(select(BreedORM).where(BreedORM.name == name))
        row = result.scalar_one_or_none()
        return breed_to_domain(row) if row is not None else None

    async def add(self, breed: Breed) -> None:
        """Stage a breed for insertion on the next flush/commit.

        When a domain ``Breed`` is supplied, it is converted to the ORM model
        before staging.
        """
        self._session.add(breed_to_orm(breed))

    async def list(self) -> list[Breed]:
        """Return all breeds ordered by identifier."""
        result = await self._session.execute(select(BreedORM).order_by(BreedORM.id))
        return [breed_to_domain(row) for row in result.scalars().all()]

    async def delete(self, breed_id: int) -> None:
        """Mark a breed row for deletion on the next flush/commit."""
        breed = await self._session.get(BreedORM, breed_id)
        if breed is not None:
            await self._session.delete(breed)


class SQLAlchemyCattleRepository(CattleRepository):
    """SQLAlchemy implementation of the cattle repository port."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize with the shared async session."""
        self._session = session
        self._loaded: dict[int, tuple[Cattle, CattleORM, int]] = {}

    def _domain(self, row: CattleORM) -> Cattle:
        entity = cattle_to_domain(row)
        self._loaded[id(entity)] = (entity, row, row.version)
        return entity

    async def lock_cattle(self, cattle_ids: Sequence[int]) -> list[Cattle]:
        result = await self._session.execute(cattle_lock_query(cattle_ids))
        return [self._domain(row) for row in result.scalars().all()]

    async def save(self, cattle: Cattle) -> None:
        loaded = self._loaded.get(id(cattle))
        row = loaded[1] if loaded else await self._session.get(CattleORM, cattle.id)
        expected = loaded[2] if loaded else cattle.version - 1
        if row is None or row.version != expected or cattle.version < expected:
            raise StaleVersionError("stale version")
        row.birth_date = cattle.birth_date
        row.notes = cattle.notes
        row.status = cattle.status
        row.archived_at = cattle.archived_at
        row.updated_at = cattle.updated_at
        row.version = cattle.version
        self._loaded[id(cattle)] = (cattle, row, cattle.version)

    def _base_query(self) -> Select[CattleORM]:
        """Select current cattle state without loading independent histories."""
        return select(CattleORM)

    async def get(self, cattle_id: int) -> Cattle | None:
        """Return the cattle with the given permanent identifier."""
        result = await self._session.execute(
            self._base_query().where(CattleORM.id == cattle_id),
        )
        row = result.scalar_one_or_none()
        return self._domain(row) if row is not None else None

    async def get_by_number_and_operational(self, cattle_number: str) -> Cattle | None:
        """Return the unarchived on-farm cattle with the given number, if any."""
        matches = await self.list_operational_by_number(cattle_number)
        return matches[0] if matches else None

    def operational_number_query(self, cattle_number: str) -> Select[CattleORM]:
        return (
            self._base_query()
            .where(CattleORM.cattle_number == cattle_number.strip())
            .where(CattleORM.status == CattleStatus.ON_FARM.value)
            .where(CattleORM.archived_at.is_(None))
            .order_by(CattleORM.id)
        )

    async def list_operational_by_number(self, cattle_number: str) -> list[Cattle]:
        result = await self._session.execute(
            self.operational_number_query(cattle_number),
        )
        return [self._domain(row) for row in result.scalars().all()]

    async def list_operational_by_numbers(
        self, cattle_numbers: Sequence[str]
    ) -> dict[str, list[Cattle]]:
        numbers = sorted({number.strip() for number in cattle_numbers})
        if not numbers:
            return {}
        result = await self._session.execute(
            self._base_query()
            .where(CattleORM.cattle_number.in_(numbers))
            .where(CattleORM.status == CattleStatus.ON_FARM.value)
            .where(CattleORM.archived_at.is_(None))
            .order_by(CattleORM.id)
        )
        grouped: dict[str, list[Cattle]] = {}
        for row in result.scalars().all():
            grouped.setdefault(row.cattle_number, []).append(self._domain(row))
        return grouped

    async def add(self, cattle: Cattle) -> None:
        """Stage a cattle record for insertion on the next flush/commit.

        When a domain ``Cattle`` is supplied, it is converted to the ORM model
        before staging. Initial status events are staged separately through the
        status-event repository.
        """
        row = cattle_to_orm(cattle)
        self._session.add(row)
        self._loaded[id(cattle)] = (cattle, row, cattle.version)

    async def list_all(self) -> list[Cattle]:
        """Return all cattle ordered by identifier."""
        result = await self._session.execute(self._base_query().order_by(CattleORM.id))
        return [self._domain(row) for row in result.scalars().all()]

    async def search(
        self,
        *,
        cattle_number: str | None = None,
        breed_id: int | None = None,
        status: CattleStatus | None = None,
        origin: CattleOrigin | None = None,
        archived: bool | None = None,
    ) -> list[Cattle]:
        """Return matching cattle ordered by identifier."""
        query = self._search_query(
            cattle_number=cattle_number,
            breed_id=breed_id,
            status=status,
            origin=origin,
            archived=archived,
        )
        result = await self._session.execute(query)
        return [self._domain(row) for row in result.scalars().all()]

    def _search_query(
        self,
        *,
        cattle_number: str | None = None,
        breed_id: int | None = None,
        status: CattleStatus | None = None,
        origin: CattleOrigin | None = None,
        archived: bool | None = None,
    ) -> Select[CattleORM]:
        """Return the deterministic cattle search query builder."""
        query = self._base_query()
        if cattle_number is not None:
            query = query.where(CattleORM.cattle_number == cattle_number)
        if breed_id is not None:
            query = query.where(CattleORM.breed_id == breed_id)
        if status is not None:
            query = query.where(CattleORM.status == status.value)
        if origin is not None:
            query = query.where(CattleORM.origin == origin.value)
        if archived is True:
            query = query.where(CattleORM.archived_at.is_not(None))
        elif archived is False:
            query = query.where(CattleORM.archived_at.is_(None))
        return query.order_by(CattleORM.id)

    async def count_by_breed_id(self, breed_id: int) -> int:
        """Return the number of cattle referencing the breed."""
        result = await self._session.execute(
            select(func.count()).select_from(CattleORM).where(CattleORM.breed_id == breed_id),
        )
        return int(result.scalar_one())


class SQLAlchemyCattleStatusEventRepository(CattleStatusEventRepository):
    """SQLAlchemy implementation of the status-event repository port."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize with the shared async session."""
        self._session = session

    async def get(self, event_id: int) -> CattleStatusEvent | None:
        """Return the event with the given permanent identifier."""
        row = await self._session.get(CattleStatusEventORM, event_id)
        return event_to_domain(row) if row is not None else None

    async def add(self, event: CattleStatusEvent) -> None:
        """Map and stage an independent append-only lifecycle event."""
        self._session.add(event_to_orm(event))

    async def list_by_cattle(self, cattle_id: int) -> list[CattleStatusEvent]:
        """Return all events for a cattle ordered by effective date then ID."""
        result = await self._session.execute(
            select(CattleStatusEventORM)
            .where(CattleStatusEventORM.cattle_id == cattle_id)
            .order_by(CattleStatusEventORM.effective_date, CattleStatusEventORM.id),
        )
        return [event_to_domain(row) for row in result.scalars().all()]


def cattle_lock_query(cattle_ids: Sequence[int]) -> Select[CattleORM]:
    """Lock in stable identifier order and refresh previously loaded state."""
    return (
        select(CattleORM)
        .where(CattleORM.id.in_(sorted(set(cattle_ids))))
        .order_by(CattleORM.id)
        .with_for_update(of=CattleORM)
        .execution_options(populate_existing=True)
    )


__all__ = [
    "SQLAlchemyBreedRepository",
    "SQLAlchemyCattleRepository",
    "SQLAlchemyCattleStatusEventRepository",
]
