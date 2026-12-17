"""Tests for development startup, readiness, and guarded reset.

These tests use mocked async engines so they do not require PostgreSQL.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, call

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from bovis.config import Environment, Settings
from bovis.infrastructure.database.models import Base
from bovis.infrastructure.database.reset import ResetNotAllowedError, reset_database
from bovis.infrastructure.database.startup import (
    check_database_readiness,
    create_database_schema,
)


class TestCreateDatabaseSchema:
    """Startup creates missing tables from current metadata."""

    async def test_create_all_is_run_inside_engine_begin(self) -> None:
        engine = MagicMock(spec=AsyncEngine)
        conn = AsyncMock()
        context_manager = AsyncMock()
        context_manager.__aenter__ = AsyncMock(return_value=conn)
        context_manager.__aexit__ = AsyncMock(return_value=None)
        engine.begin.return_value = context_manager

        await create_database_schema(engine)

        engine.begin.assert_called_once()
        conn.run_sync.assert_awaited_once_with(Base.metadata.create_all)


class TestCheckDatabaseReadiness:
    """Readiness probes PostgreSQL with a simple query."""

    async def test_ready_when_query_succeeds(self) -> None:
        engine = MagicMock(spec=AsyncEngine)
        conn = AsyncMock()
        context_manager = AsyncMock()
        context_manager.__aenter__ = AsyncMock(return_value=conn)
        context_manager.__aexit__ = AsyncMock(return_value=None)
        engine.connect.return_value = context_manager

        ready = await check_database_readiness(engine)

        assert ready is True
        conn.execute.assert_awaited_once()

    async def test_not_ready_when_connection_fails(self) -> None:
        engine = MagicMock(spec=AsyncEngine)
        engine.connect.side_effect = OSError("cannot connect")

        ready = await check_database_readiness(engine)

        assert ready is False


class TestResetDatabase:
    """Reset is allowed only in explicitly confirmed non-production mode."""

    @pytest.fixture
    def engine(self) -> MagicMock:
        engine = MagicMock(spec=AsyncEngine)
        conn = AsyncMock()
        context_manager = AsyncMock()
        context_manager.__aenter__ = AsyncMock(return_value=conn)
        context_manager.__aexit__ = AsyncMock(return_value=None)
        engine.begin.return_value = context_manager
        return engine

    async def test_reset_recreates_schema_when_allowed(self, engine: MagicMock) -> None:
        settings = Settings(
            environment=Environment.DEVELOPMENT,
            allow_schema_reset=True,
        )

        await reset_database(engine, settings, confirmed=True)

        engine.begin.assert_called_once()
        conn = engine.begin.return_value.__aenter__.return_value
        assert conn.run_sync.await_args_list == [
            call(Base.metadata.drop_all),
            call(Base.metadata.create_all),
        ]

    async def test_reset_refused_in_production(self, engine: MagicMock) -> None:
        settings = Settings(
            environment=Environment.PRODUCTION,
            secret_key="a-production-secret-that-is-long-enough-for-use",
            allow_schema_reset=False,
        )

        with pytest.raises(ResetNotAllowedError, match="not allowed in production"):
            await reset_database(engine, settings, confirmed=True)

        engine.begin.assert_not_called()

    async def test_reset_refused_when_not_enabled(self, engine: MagicMock) -> None:
        settings = Settings(
            environment=Environment.DEVELOPMENT,
            allow_schema_reset=False,
        )

        with pytest.raises(ResetNotAllowedError, match="not enabled"):
            await reset_database(engine, settings, confirmed=True)

        engine.begin.assert_not_called()

    async def test_reset_refused_without_confirmation(self, engine: MagicMock) -> None:
        settings = Settings(
            environment=Environment.DEVELOPMENT,
            allow_schema_reset=True,
        )

        with pytest.raises(ResetNotAllowedError, match="requires explicit confirmation"):
            await reset_database(engine, settings, confirmed=False)

        engine.begin.assert_not_called()
