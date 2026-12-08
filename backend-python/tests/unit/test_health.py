"""Tests for runtime health endpoints and app factory wiring."""

from __future__ import annotations

from unittest.mock import MagicMock

from sqlalchemy.ext.asyncio import AsyncEngine

from bovis.api.main import create_app
from bovis.api.routers.health import _default_readiness, readiness


class TestReadinessEndpoint:
    """The readiness endpoint distinguishes ok and not-ready states."""

    async def test_readiness_returns_ok_when_true(self) -> None:
        result = await readiness(ready=True)
        assert result == {"status": "ok"}

    async def test_readiness_returns_not_ready_when_false(self) -> None:
        result = await readiness(ready=False)
        assert result == {"status": "not_ready"}

    async def test_default_readiness_returns_true(self) -> None:
        assert await _default_readiness() is True


class TestAppFactoryWiring:
    """The factory wires optional engine and readiness checker."""

    def test_openapi_includes_health_endpoints(self) -> None:
        app = create_app()
        schema = app.openapi()
        assert "/health/live" in schema["paths"]
        assert "/health/ready" in schema["paths"]

    def test_readiness_checker_override_is_applied(self) -> None:
        async def always_not_ready() -> bool:
            return False

        app = create_app(readiness_checker=always_not_ready)
        assert app.dependency_overrides.get(_default_readiness) is always_not_ready

    def test_engine_is_accepted_without_triggering_connection(self) -> None:
        engine = MagicMock(spec=AsyncEngine)
        app = create_app(engine=engine)
        schema = app.openapi()
        assert "/health/live" in schema["paths"]
        engine.connect.assert_not_called()
