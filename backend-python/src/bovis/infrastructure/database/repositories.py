"""SQLAlchemy-backed repository adapters.

Repositories stage changes through the shared async session and never commit
independently. Commit ownership lives exclusively in the unit of work.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.ports import Repository


class SQLAlchemyRepository[T](Repository[T]):
    """Generic SQLAlchemy repository that delegates persistence to a session."""

    def __init__(self, session: AsyncSession, model_class: type[T]) -> None:
        """Initialize with the shared session and mapped model class."""
        self._session = session
        self._model_class = model_class

    async def get(self, entity_id: int) -> T | None:
        """Return the mapped row with the given primary key, if any."""
        return await self._session.get(self._model_class, entity_id)

    async def add(self, entity: T) -> None:
        """Stage *entity* for insertion on the next flush/commit."""
        self._session.add(entity)

    async def list(self) -> list[T]:
        """Return all rows for the configured model."""
        result = await self._session.execute(select(self._model_class))
        return list(result.scalars().all())


__all__ = ["SQLAlchemyRepository"]
