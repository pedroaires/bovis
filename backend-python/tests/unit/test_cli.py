"""Tests for the backend CLI."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from bovis.__main__ import main
from bovis.config import Environment, Settings
from bovis.domain.identity import FirstAdminAlreadyExistsError
from bovis.infrastructure.database.demo_seed import (
    WEIGHING_DAYS_AGO,
    DemoSeedNotAllowedError,
    DemoSeedSummary,
)
from bovis.infrastructure.database.models import Base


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

    @pytest.mark.parametrize(
        "environment, message",
        [
            (Environment.PRODUCTION, "not allowed in production"),
            (Environment.DEVELOPMENT, "schema reset is not enabled"),
        ],
    )
    def test_reset_command_refuses_unsafe_settings(
        self, mock_engine: MagicMock, environment, message
    ) -> None:
        from bovis.infrastructure.database.reset import ResetNotAllowedError

        settings = Settings(
            environment=environment,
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
            pytest.raises(ResetNotAllowedError, match=message),
        ):
            main(["reset", "--yes"])

        run_mock.assert_not_called()
        mock_engine.begin.assert_not_called()
        mock_engine.dispose.assert_awaited_once()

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
        connection = mock_engine.begin.return_value.__aenter__.return_value
        assert connection.run_sync.await_args_list == [
            call(Base.metadata.drop_all),
            call(Base.metadata.create_all),
        ]
        mock_engine.dispose.assert_awaited_once()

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
        session.rollback = AsyncMock()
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
        mock_session.close.assert_awaited_once()
        mock_engine.dispose.assert_awaited_once()

    def test_bootstrap_admin_if_missing_skips_existing_account(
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
            ),
            patch("bovis.__main__.SQLAlchemyUserRepository"),
            patch("bovis.__main__.BootstrapFirstAdmin") as handler_mock,
        ):
            handler_mock.return_value = AsyncMock(
                side_effect=FirstAdminAlreadyExistsError("first administrator already exists"),
            )
            result = main(
                [
                    "bootstrap-admin",
                    "--email",
                    "admin@example.com",
                    "--display-name",
                    "Admin",
                    "--password",
                    "password123",
                    "--if-missing",
                ],
            )

        assert result == 0
        handler_mock.return_value.assert_awaited_once_with(
            email="admin@example.com",
            display_name="Admin",
            password="password123",
        )
        mock_session.rollback.assert_awaited_once()
        mock_session.commit.assert_not_awaited()
        mock_session.close.assert_awaited_once()
        mock_engine.dispose.assert_awaited_once()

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


class TestSeedDemoCommand:
    """The seed-demo command is development-only and leaves existing data intact."""

    def test_demo_weighing_dates_follow_all_demo_purchase_dates(self) -> None:
        earliest_purchase_days_ago = 120
        assert all(days_ago < earliest_purchase_days_ago for days_ago in WEIGHING_DAYS_AGO)

    def test_seed_demo_refuses_production_before_connecting(self) -> None:
        settings = Settings(
            environment=Environment.PRODUCTION,
            secret_key="a-production-secret-that-is-long-enough-for-use",
        )

        with (
            patch("bovis.__main__.load_settings", return_value=settings),
            patch("bovis.__main__.create_async_engine_from_settings") as engine_factory,
            pytest.raises(DemoSeedNotAllowedError, match="only be seeded"),
        ):
            main(["seed-demo"])

        engine_factory.assert_not_called()

    def test_seed_demo_runs_and_disposes_engine(self) -> None:
        settings = Settings()
        engine = MagicMock(spec=AsyncEngine)
        engine.dispose = AsyncMock()
        summary = DemoSeedSummary(
            breeds=2,
            cattle=8,
            purchase_transactions=1,
            sale_transactions=3,
            weighings=80,
            medications=3,
            treatments=4,
        )

        with (
            patch("bovis.__main__.load_settings", return_value=settings),
            patch(
                "bovis.__main__.create_async_engine_from_settings",
                return_value=engine,
            ),
            patch(
                "bovis.__main__.seed_demo_data",
                new=AsyncMock(return_value=summary),
            ) as seed_mock,
        ):
            result = main(["seed-demo"])

        assert result == 0
        seed_mock.assert_awaited_once_with(engine, settings)
        engine.dispose.assert_awaited_once()
