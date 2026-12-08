"""SQLAlchemy-backed cattle registry repositories.

Repositories stage changes through the shared async session and never commit
independently. Commit ownership lives exclusively in the unit of work.
"""

from __future__ import annotations

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.ports import (
    Breed,
    BreedRepository,
    Cattle,
    CattleRepository,
    CattleStatusEvent,
    CattleStatusEventRepository,
)
from bovis.domain.cattle import CattleOrigin, CattleStatus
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
        return await self._session.get(BreedORM, breed_id)

    async def get_by_name(self, name: str) -> Breed | None:
        """Return the breed with the given normalized name, if any."""
        result = await self._session.execute(select(BreedORM).where(BreedORM.name == name))
        return result.scalar_one_or_none()

    async def add(self, breed: Breed) -> None:
        """Stage a breed for insertion on the next flush/commit.

        When a domain ``Breed`` is supplied, it is converted to the ORM model
        before staging.
        """
        if isinstance(breed, BreedORM):
            self._session.add(breed)
            return
        orm_breed = BreedORM(
            id=breed.id,
            name=breed.name,
            display_name=breed.display_name,
            created_at=breed.created_at,
            updated_at=breed.updated_at,
            version=breed.version,
        )
        self._session.add(orm_breed)

    async def list(self) -> list[Breed]:
        """Return all breeds ordered by identifier."""
        result = await self._session.execute(select(BreedORM).order_by(BreedORM.id))
        return list(result.scalars().all())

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

    def _base_query(self) -> Select[CattleORM]:
        """Return the cattle select builder (status events load via selectin)."""
        return select(CattleORM)

    async def get(self, cattle_id: int) -> Cattle | None:
        """Return the cattle with the given permanent identifier."""
        result = await self._session.execute(
            self._base_query().where(CattleORM.id == cattle_id),
        )
        return result.scalar_one_or_none()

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
        return list(result.scalars().all())

    async def add(self, cattle: Cattle) -> None:
        """Stage a cattle record for insertion on the next flush/commit.

        When a domain ``Cattle`` is supplied, it is converted to the ORM model
        before staging. Initial status events are staged separately through the
        status-event repository.
        """
        if isinstance(cattle, CattleORM):
            self._session.add(cattle)
            return
        orm_cattle = CattleORM(
            id=cattle.id,
            cattle_number=cattle.cattle_number,
            breed_id=cattle.breed_id,
            origin=cattle.origin,
            registration_date=cattle.registration_date,
            birth_date=cattle.birth_date,
            status=cattle.status,
            notes=cattle.notes,
            archived_at=cattle.archived_at,
            created_at=cattle.created_at,
            updated_at=cattle.updated_at,
            version=cattle.version,
        )
        self._session.add(orm_cattle)

    async def list_all(self) -> list[Cattle]:
        """Return all cattle ordered by identifier."""
        result = await self._session.execute(self._base_query().order_by(CattleORM.id))
        return list(result.scalars().all())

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
        return list(result.scalars().all())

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
        return await self._session.get(CattleStatusEventORM, event_id)

    async def add(self, event: CattleStatusEvent) -> None:
        """Stage a status event for insertion on the next flush/commit.

        When a domain ``CattleStatusEvent`` is supplied, it is converted to the
        ORM model before staging. ORM events that already belong to a tracked
        cattle relationship are left in place.
        """
        if isinstance(event, CattleStatusEventORM):
            return
        self._session.add(_to_orm_event(event))

    async def list_by_cattle(self, cattle_id: int) -> list[CattleStatusEvent]:
        """Return all events for a cattle ordered by effective date then ID."""
        result = await self._session.execute(
            select(CattleStatusEventORM)
            .where(CattleStatusEventORM.cattle_id == cattle_id)
            .order_by(CattleStatusEventORM.effective_date, CattleStatusEventORM.id),
        )
        return list(result.scalars().all())


def _to_orm_event(event: CattleStatusEvent) -> CattleStatusEventORM:
    """Convert a domain status event to the ORM model."""
    if isinstance(event, CattleStatusEventORM):
        return event
    return CattleStatusEventORM(
        id=event.id,
        cattle_id=event.cattle_id,
        previous_status=event.previous_status,
        new_status=event.new_status,
        effective_date=event.effective_date,
        reason=event.reason,
        actor_id=event.actor_id,
        related_transaction_id=event.related_transaction_id,
        created_at=event.created_at,
    )


__all__ = [
    "SQLAlchemyBreedRepository",
    "SQLAlchemyCattleRepository",
    "SQLAlchemyCattleStatusEventRepository",
]
