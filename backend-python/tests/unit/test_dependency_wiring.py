from unittest.mock import AsyncMock, MagicMock

from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.requests import Request

from bovis.api.dependencies import get_engine, get_login_limiter, get_settings, get_uow
from bovis.api.main import create_app
from bovis.config import Settings


def request_for(app):
    return Request({"type": "http", "app": app, "headers": [], "method": "GET", "path": "/"})


async def test_application_dependencies_use_injected_settings_engine_and_shared_limiter():
    settings = Settings(login_attempt_limit=1)
    engine = MagicMock(spec=AsyncEngine)
    app = create_app(settings, engine=engine)
    request = request_for(app)
    assert await get_settings(request) is settings
    assert get_engine(request) is engine
    limiter = get_login_limiter(request)
    await limiter.record_attempt("user@example.com")
    assert get_login_limiter(request).is_limited("user@example.com")


def test_every_uow_dependency_commits_before_response_delivery_with_one_scope():
    def walk(node):
        yield node
        for child in node.dependencies:
            yield from walk(child)

    def routes(router):
        for route in router.routes:
            if hasattr(route, "original_router"):
                yield from routes(route.original_router)
            else:
                yield route

    checked = 0
    for route in routes(create_app()):
        if not isinstance(route, APIRoute):
            continue
        sessions = [node for node in walk(route.dependant) if node.call is get_uow]
        checked += len(sessions)
        assert all(node.scope == "function" for node in sessions), route.path
    assert checked > 0


async def test_lifespan_initializes_schema_and_disposes_engine(monkeypatch):
    from bovis.api import main

    engine = MagicMock(spec=AsyncEngine)
    initialize = AsyncMock()
    monkeypatch.setattr(main, "create_database_schema", initialize)
    app = create_app(engine=engine)
    async with app.router.lifespan_context(app):
        initialize.assert_awaited_once_with(engine)
    engine.dispose.assert_awaited_once()


async def test_offline_inspection_lifespan_does_not_initialize_schema(monkeypatch):
    from bovis.api import main

    initialize = AsyncMock()
    monkeypatch.setattr(main, "create_database_schema", initialize)
    app = create_app()
    async with app.router.lifespan_context(app):
        assert app.openapi()
    initialize.assert_not_called()
