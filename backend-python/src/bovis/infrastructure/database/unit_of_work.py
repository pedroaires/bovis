"""SQLAlchemy unit of work.

The unit of work owns the async session and is the only component that commits
or rolls back. Repositories receive the session but are not allowed to commit.
"""

from __future__ import annotations

from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm.exc import StaleDataError

from bovis.application.ports import UnitOfWork
from bovis.domain.cattle import StaleVersionError
from bovis.infrastructure.database.session import create_session_factory


class SQLAlchemyUnitOfWork(UnitOfWork):
    """Async SQLAlchemy unit of work with exclusive commit/rollback ownership."""

    @staticmethod
    def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
        """Delegate to shared session configuration, retaining the UoW test seam."""
        return create_session_factory(engine)

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        """Initialize with a session factory."""
        self._session_factory = session_factory
        self._session: AsyncSession | None = None
        self._lock_requests: list[tuple[str, int]] = []

    async def __aenter__(self) -> SQLAlchemyUnitOfWork:
        """Create a new session for the unit of work."""
        self._session = self._session_factory()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Commit on success, rollback on failure, and close the session."""
        try:
            if exc_type is not None:
                await self.rollback()
                if isinstance(exc, StaleDataError):
                    raise StaleVersionError("stale version") from exc
            else:
                try:
                    await self.commit()
                except StaleDataError as error:
                    await self.rollback()
                    raise StaleVersionError("stale version") from error
                except BaseException:
                    await self.rollback()
                    raise
        finally:
            if self._session is not None:
                await self._session.close()
                self._session = None

    async def commit(self) -> None:
        """Flush and commit all staged changes atomically."""
        if self._session is None:
            raise RuntimeError("unit of work has no active session")
        await self._session.commit()

    async def rollback(self) -> None:
        """Rollback the current transaction, discarding staged changes."""
        if self._session is None:
            raise RuntimeError("unit of work has no active session")
        await self._session.rollback()

    def request_lock(self, resource_type: str, resource_id: int) -> None:
        """Record an intent to lock a resource in sorted order."""
        self._lock_requests.append((resource_type, resource_id))

    @property
    def session(self) -> AsyncSession:
        """Return the active session for repository construction."""
        if self._session is None:
            raise RuntimeError("unit of work has no active session")
        return self._session

    @property
    def lock_order(self) -> list[tuple[str, int]]:
        """Return lock requests in the order they were requested."""
        return self._lock_requests.copy()


__all__ = ["SQLAlchemyUnitOfWork"]
