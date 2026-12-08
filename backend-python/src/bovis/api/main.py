"""FastAPI application factory and router composition."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.exceptions import HTTPException

from bovis.config import Settings
from bovis.domain.errors import DomainError as DomainErrorBase
from bovis.infrastructure.adapters.login_limiter import InMemoryLoginLimiter
from bovis.infrastructure.database.session import create_async_engine_from_settings
from bovis.infrastructure.database.startup import (
    create_database_readiness_checker,
    create_database_schema,
)
from bovis.infrastructure.logging import configure_logging

from .conventions import PROBLEM_RESPONSES
from .dependencies import map_domain_error_to_http
from .middleware import RequestIdMiddleware
from .problem_details import DomainError, problem_response
from .routers.auth import router as auth_router
from .routers.cattle import breeds_router as cattle_breeds_router
from .routers.cattle import cattle_router
from .routers.health import ReadinessChecker, _default_readiness
from .routers.health import router as health_router
from .routers.transaction import router as transaction_router
from .routers.treatment import medications_router as treatment_medications_router
from .routers.treatment import treatments_router
from .routers.users import router as users_router
from .routers.weighing import router as weighing_router


def _domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Map domain errors to problem-detail responses."""
    domain_exc = exc if isinstance(exc, DomainErrorBase) else DomainErrorBase("unexpected error")
    http_exc = map_domain_error_to_http(domain_exc)
    return JSONResponse(
        status_code=http_exc.status_code,
        media_type="application/problem+json",
        content=jsonable_encoder(
            {
                "type": "about:blank",
                "title": HTTPStatus(http_exc.status_code).phrase,
                "status": http_exc.status_code,
                "code": getattr(domain_exc, "code", "DOMAIN_ERROR"),
                "detail": http_exc.detail,
                "instance": str(request.url.path),
                "requestId": getattr(request.state, "request_id", ""),
                "errors": getattr(domain_exc, "errors", []),
            }
        ),
    )


def _create_lifespan(
    engine: AsyncEngine | None,
    runtime_engine: AsyncEngine,
    settings: Settings,
) -> Any:
    """Return an async context manager for application lifespan events.

    When *engine* is provided, the lifespan creates missing tables on startup.
    Importing and inspecting the factory never triggers this code, so the app
    can be created without a running PostgreSQL instance.
    """

    @asynccontextmanager
    async def _lifespan(app: FastAPI) -> AsyncIterator[None]:  # noqa: ARG001
        configure_logging(settings.log_level)
        try:
            if engine is not None:
                await create_database_schema(engine)
            yield
        finally:
            await runtime_engine.dispose()

    return _lifespan


def create_app(
    settings: Settings | None = None,
    *,
    engine: AsyncEngine | None = None,
    readiness_checker: ReadinessChecker | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application.

    Args:
        settings: Optional settings instance. When omitted, cached settings are
            loaded from the environment.
        engine: Optional async engine. When provided, startup creates missing
            tables from current model metadata.
        readiness_checker: Optional async callable that returns True when the
            application is ready to serve traffic. When omitted, readiness
            reports ok so the app can be inspected without PostgreSQL.

    Returns:
        Configured FastAPI application.
    """
    settings = settings or Settings()
    runtime_engine = engine if engine is not None else create_async_engine_from_settings(settings)

    app = FastAPI(
        title="Bovis API",
        description="English replacement API for Bovis farm management.",
        version="0.1.0",
        docs_url="/docs" if settings.expose_openapi else None,
        redoc_url="/redoc" if settings.expose_openapi else None,
        openapi_url="/openapi.json" if settings.expose_openapi else None,
        lifespan=_create_lifespan(engine, runtime_engine, settings),
        responses=PROBLEM_RESPONSES,
    )
    app.state.settings = settings
    app.state.engine = runtime_engine
    app.state.login_limiter = InMemoryLoginLimiter(limit=settings.login_attempt_limit)

    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.add_exception_handler(DomainError, problem_response)
    app.add_exception_handler(DomainErrorBase, _domain_error_handler)
    app.add_exception_handler(RequestValidationError, problem_response)
    app.add_exception_handler(HTTPException, problem_response)
    app.add_exception_handler(Exception, problem_response)

    app.dependency_overrides[_default_readiness] = (
        readiness_checker or create_database_readiness_checker(runtime_engine)
    )

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(users_router)
    app.include_router(cattle_breeds_router)
    app.include_router(cattle_router)
    app.include_router(weighing_router)
    app.include_router(treatment_medications_router)
    app.include_router(treatments_router)
    app.include_router(transaction_router)

    def canonical_openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            document = get_openapi(
                title=app.title,
                version=app.version,
                description=app.description,
                routes=app.routes,
            )
            for operations in document["paths"].values():
                for operation in operations.values():
                    for code, response in operation.get("responses", {}).items():
                        if code.isdigit() and int(code) >= 400:
                            response["content"] = {
                                "application/problem+json": {
                                    "schema": {"$ref": "#/components/schemas/ProblemResponse"}
                                }
                            }
            app.openapi_schema = document
        return app.openapi_schema

    app.openapi = canonical_openapi  # type: ignore[method-assign]
    return app


__all__ = ["create_app"]
