"""Unit tests for SQLAlchemy repositories and unit of work.

These tests use mocked async sessions so they execute without PostgreSQL or a
real database driver. They verify that repositories stage changes through the
session and never commit independently, while the unit of work owns commit and
rollback.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from bovis.infrastructure.database.models import User
from bovis.infrastructure.database.repositories import SQLAlchemyRepository
from bovis.infrastructure.database.session import create_session_factory
from bovis.infrastructure.database.unit_of_work import SQLAlchemyUnitOfWork


class TestSQLAlchemyRepository:
    """Repositories delegate to the shared async session."""

    @pytest.fixture
    def session(self) -> AsyncMock:
        return AsyncMock(spec=AsyncSession)

    async def test_get_uses_session_get(self, session: AsyncMock) -> None:
        expected = MagicMock()
        session.get.return_value = expected
        repo: SQLAlchemyRepository[User] = SQLAlchemyRepository(session, User)

        result = await repo.get(42)

        session.get.assert_awaited_once_with(User, 42)
        assert result is expected

    async def test_add_stages_entity_via_session_add(self, session: AsyncMock) -> None:
        repo: SQLAlchemyRepository[User] = SQLAlchemyRepository(session, User)
        entity = MagicMock()

        await repo.add(entity)

        session.add.assert_called_once_with(entity)
        session.commit.assert_not_called()

    async def test_list_executes_select_for_model(self, session: AsyncMock) -> None:
        scalar_mock = MagicMock()
        scalar_mock.all.return_value = []
        result_mock = MagicMock()
        result_mock.scalars.return_value = scalar_mock
        session.execute.return_value = result_mock
        repo: SQLAlchemyRepository[User] = SQLAlchemyRepository(session, User)

        items = await repo.list()

        assert items == []
        session.execute.assert_awaited_once()


class TestSQLAlchemyUnitOfWork:
    """The unit of work owns the session, commit, and rollback."""

    @pytest.fixture
    def session(self) -> AsyncMock:
        return AsyncMock(spec=AsyncSession)

    @pytest.fixture
    def uow(self, session: AsyncMock) -> SQLAlchemyUnitOfWork:
        factory = MagicMock(spec=async_sessionmaker)
        factory.return_value = session
        return SQLAlchemyUnitOfWork(factory)

    async def test_commit_is_delegated_to_session(
        self, uow: SQLAlchemyUnitOfWork, session: AsyncMock
    ) -> None:
        async with uow:
            pass

        session.commit.assert_awaited_once()
        session.rollback.assert_not_called()
        session.close.assert_awaited_once()

    async def test_rollback_on_exception(
        self, uow: SQLAlchemyUnitOfWork, session: AsyncMock
    ) -> None:
        with pytest.raises(ValueError, match="boom"):
            async with uow:
                raise ValueError("boom")

        session.commit.assert_not_called()
        session.rollback.assert_awaited_once()
        session.close.assert_awaited_once()

    async def test_request_lock_records_intent(self, uow: SQLAlchemyUnitOfWork) -> None:
        async with uow as ctx:
            ctx.request_lock("cattle", 3)
            ctx.request_lock("cattle", 1)

        assert uow.lock_order == [("cattle", 3), ("cattle", 1)]

    async def test_session_property_returns_active_session(
        self, uow: SQLAlchemyUnitOfWork, session: AsyncMock
    ) -> None:
        async with uow as ctx:
            assert ctx.session is session

    def test_session_property_raises_when_not_entered(self) -> None:
        uow = SQLAlchemyUnitOfWork(MagicMock(spec=async_sessionmaker))
        with pytest.raises(RuntimeError, match="no active session"):
            _ = uow.session

    def test_session_factory_delegates_to_canonical_helper(self) -> None:
        engine = MagicMock(spec=AsyncEngine)
        with patch("bovis.infrastructure.database.unit_of_work.create_session_factory") as create:
            factory = SQLAlchemyUnitOfWork.create_session_factory(engine)
        create.assert_called_once_with(engine)
        assert factory is create.return_value

    def test_canonical_session_factory_preserves_session_configuration(self) -> None:
        engine = MagicMock(spec=AsyncEngine)
        factory = create_session_factory(engine)
        assert factory.class_ is AsyncSession
        assert factory.kw["bind"] is engine
        assert factory.kw["expire_on_commit"] is False
