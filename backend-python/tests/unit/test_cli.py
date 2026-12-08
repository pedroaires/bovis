"""Tests for the backend CLI."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from bovis.__main__ import main
from bovis.config import Environment, Settings


class TestResetCommand:
    """The reset command refuses production and requires confirmation."""

    @pytest.fixture
    def mock_engine(self) -> MagicMock:
        engine = MagicMock(spec=AsyncEngine)
        conn = AsyncMock()
        context_manager = AsyncMock()
        context_manager.__aenter__ = AsyncMock(return_value=conn)
        context_manager.__aexit__ = AsyncMock(return_value=None)
        engine.begin.return_value = context_manager
        return engine

    def test_reset_command_refuses_production(self, mock_engine: MagicMock) -> None:
        from bovis.infrastructure.database.reset import ResetNotAllowedError

        settings = Settings(
            environment=Environment.PRODUCTION,
            secret_key="a-production-secret-that-is-long-enough-for-use",
            allow_schema_reset=False,
        )

        with (
            patch("bovis.__main__.load_settings", return_value=settings),
            patch(
                "bovis.__main__.create_async_engine_from_settings",
                return_value=mock_engine,
            ),
            patch("bovis.__main__.uvicorn.run") as run_mock,
            pytest.raises(ResetNotAllowedError, match="not allowed in production"),
        ):
            main(["reset", "--yes"])

        run_mock.assert_not_called()
        mock_engine.begin.assert_not_called()

    def test_reset_command_runs_when_allowed(self, mock_engine: MagicMock) -> None:
        settings = Settings(
            environment=Environment.DEVELOPMENT,
            allow_schema_reset=True,
        )

        with (
            patch("bovis.__main__.load_settings", return_value=settings),
            patch(
                "bovis.__main__.create_async_engine_from_settings",
                return_value=mock_engine,
            ),
            patch("bovis.__main__.uvicorn.run") as run_mock,
        ):
            result = main(["reset", "--yes"])

        assert result == 0
        run_mock.assert_not_called()
        mock_engine.begin.assert_called_once()

    def test_reset_command_refuses_without_confirmation(self, mock_engine: MagicMock) -> None:
        from bovis.infrastructure.database.reset import ResetNotAllowedError

        settings = Settings(
            environment=Environment.DEVELOPMENT,
            allow_schema_reset=True,
        )

        with (
            patch("bovis.__main__.load_settings", return_value=settings),
            patch(
                "bovis.__main__.create_async_engine_from_settings",
                return_value=mock_engine,
            ),
            patch("bovis.__main__.uvicorn.run") as run_mock,
            pytest.raises(ResetNotAllowedError, match="requires explicit confirmation"),
        ):
            main(["reset"])

        run_mock.assert_not_called()
        mock_engine.begin.assert_not_called()

    def test_serve_command_starts_uvicorn(self, mock_engine: MagicMock) -> None:
        settings = Settings()

        with (
            patch("bovis.__main__.load_settings", return_value=settings),
            patch(
                "bovis.__main__.create_async_engine_from_settings",
                return_value=mock_engine,
            ),
            patch("bovis.__main__.uvicorn.run") as run_mock,
        ):
            result = main(["serve"])

        assert result == 0
        run_mock.assert_called_once()


class TestBootstrapAdminCommand:
    """The bootstrap-admin command creates the first administrator exactly once."""

    @pytest.fixture
    def mock_session(self) -> MagicMock:
        session = MagicMock()
        session.commit = AsyncMock()
        session.close = AsyncMock()
        return session

    @pytest.fixture
    def mock_session_factory(self, mock_session: MagicMock) -> MagicMock:
        factory = MagicMock()
        context_manager = MagicMock()
        context_manager.__aenter__ = AsyncMock(return_value=mock_session)
        context_manager.__aexit__ = AsyncMock(return_value=None)
        factory.return_value = context_manager
        return factory

    @pytest.fixture
    def mock_engine(self) -> MagicMock:
        engine = MagicMock(spec=AsyncEngine)
        engine.dispose = AsyncMock()
        return engine

    def test_bootstrap_admin_creates_user(
        self,
        mock_engine: MagicMock,
        mock_session_factory: MagicMock,
        mock_session: MagicMock,
    ) -> None:
        settings = Settings()

        with (
            patch("bovis.__main__.load_settings", return_value=settings),
            patch(
                "bovis.__main__.create_async_engine_from_settings",
                return_value=mock_engine,
            ),
            patch(
                "bovis.__main__.create_session_factory",
                return_value=mock_session_factory,
            ) as factory_mock,
            patch("bovis.__main__.SQLAlchemyUserRepository"),
            patch("bovis.__main__.BootstrapFirstAdmin") as handler_mock,
        ):
            user_mock = MagicMock()
            user_mock.email = "admin@example.com"
            user_mock.id = 1
            handler_mock.return_value = AsyncMock(return_value=user_mock)
            result = main(
                [
                    "bootstrap-admin",
                    "--email",
                    "admin@example.com",
                    "--display-name",
                    "Admin",
                    "--password",
                    "password123",
                ],
            )

        assert result == 0
        factory_mock.assert_called_once_with(mock_engine)
        handler_mock.return_value.assert_awaited_once_with(
            email="admin@example.com",
            display_name="Admin",
            password="password123",
        )
        mock_session.commit.assert_awaited_once()

    def test_bootstrap_admin_refuses_missing_password(self, mock_engine: MagicMock) -> None:
        settings = Settings()

        with (
            patch("bovis.__main__.load_settings", return_value=settings),
            patch(
                "bovis.__main__.create_async_engine_from_settings",
                return_value=mock_engine,
            ),
            pytest.raises(SystemExit),
        ):
            main(
                [
                    "bootstrap-admin",
                    "--email",
                    "admin@example.com",
                    "--display-name",
                    "Admin",
                ],
            )
