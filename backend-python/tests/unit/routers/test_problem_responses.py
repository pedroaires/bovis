"""Exercise the common error boundary through ASGI, without a database."""

import asyncio
import json
from datetime import datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import Query
from fastapi.exceptions import RequestValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from bovis.api import dependencies
from bovis.api.main import create_app
from bovis.api.problem_details import exception_to_problem, problem_response
from bovis.api.schemas.errors import ProblemResponse
from bovis.domain.cattle_numbers import DuplicateNumberConfirmationRequiredError
from bovis.domain.errors import DomainError, ValidationError
from bovis.domain.identity import RefreshSession
from bovis.domain.transaction import ReversalBlockedError
from bovis.infrastructure.database.unit_of_work import SQLAlchemyUnitOfWork
from bovis.infrastructure.fakes import FakeTokenService, FixedClock
from bovis.infrastructure.fakes.identity import InMemoryRefreshSessionRepository


async def request(app, path, *, method="GET", body=None, on_start=None, expected_error=None):
    """Drive one ASGI request; inspect response start before any bytes are sent."""
    messages = []
    delivered = False
    complete = asyncio.Event()
    content = json.dumps(body).encode() if body is not None else b""

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": content, "more_body": False}
        await complete.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start" and on_start is not None:
            on_start(message["status"])
        messages.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            complete.set()

    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": method, "scheme": "http",
        "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
        "headers": [(b"x-request-id", b"request-1"), (b"content-type", b"application/json")],
        "server": ("testserver", 80), "client": ("127.0.0.1", 123),
    }
    caught = None
    try:
        await app(scope, receive, send)
    except Exception as error:
        # Starlette sends the 500, then rethrows unexpected errors to the server.
        if expected_error is None:
            raise
        assert isinstance(error, expected_error)
        caught = error
    if expected_error is not None:
        assert caught is not None
    start = next(message for message in messages if message["type"] == "http.response.start")
    payload = b"".join(
        message.get("body", b"") for message in messages if message["type"] == "http.response.body"
    )
    return start["status"], dict(start["headers"]), json.loads(payload)


@pytest.fixture
async def app():
    application = create_app()
    yield application
    await application.state.engine.dispose()


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("AUTHENTICATION_FAILED", 401), ("REFRESH_REUSE", 401), ("NOT_PERMITTED", 403),
        ("USER_NOT_FOUND", 404), ("EMAIL_IN_USE", 409), ("RATE_LIMITED", 429),
        ("BREED_NOT_FOUND", 404), ("CATTLE_NOT_FOUND", 404), ("CATTLE_NUMBER_CONFLICT", 409),
        ("TRANSACTION_CONFLICT", 409), ("TRANSACTION_NOT_FOUND", 404), ("REVERSAL_BLOCKED", 409),
        ("DUPLICATE_CATTLE_NUMBER_CONFIRMATION_REQUIRED", 409), ("BREED_IN_USE", 409),
        ("STALE_VERSION", 409), ("INVALID_LIFECYCLE_TRANSITION", 409),
        ("LIFECYCLE_DATE_CONFLICT", 409), ("MEDICATION_NOT_FOUND", 404),
        ("MEDICATION_NAME_CONFLICT", 409), ("TREATMENT_NOT_FOUND", 404),
        ("WEIGHING_NOT_FOUND", 404), ("DUPLICATE_DAILY_WEIGHING", 409),
        ("BATCH_VALIDATION_FAILED", 400), ("VALIDATION_ERROR", 400), ("DOMAIN_ERROR", 400),
    ],
)
def test_domain_status_mapping_is_unchanged(code, status):
    error = DomainError("business detail")
    error.code = code
    problem = exception_to_problem(error, request_id="request-1", instance="/test")
    assert isinstance(problem, ProblemResponse)
    assert problem.model_dump(by_alias=True) == {
        "type": "about:blank", "title": HTTPStatus(status).phrase, "status": status,
        "code": code, "detail": "business detail", "requestId": "request-1",
        "instance": "/test", "errors": [],
    }


def test_all_exception_types_register_the_same_handler(app):
    for exception in [DomainError, HTTPException, RequestValidationError, Exception]:
        assert app.exception_handlers[exception] is problem_response


@pytest.mark.parametrize(
    ("error", "status", "code", "detail", "extra_headers"),
    [
        (ValidationError("future date"), 400, "VALIDATION_ERROR", "future date", {}),
        (
            HTTPException(401, "credentials required", headers={"WWW-Authenticate": "Bearer"}),
            401, "HTTP_401", "credentials required", {b"www-authenticate": b"Bearer"},
        ),
        (
            HTTPException(429, {"private": "not public"}, headers={"Retry-After": "60"}),
            429, "HTTP_429", "Request failed.", {b"retry-after": b"60"},
        ),
    ],
)
async def test_domain_and_http_errors_use_common_response(
    app, error, status, code, detail, extra_headers
):
    @app.get("/test-error")
    async def fail():
        raise error

    actual_status, headers, body = await request(app, "/test-error")
    assert actual_status == status
    assert headers[b"content-type"] == b"application/problem+json"
    assert headers[b"x-request-id"] == b"request-1"
    assert extra_headers.items() <= headers.items()
    assert body == {
        "type": "about:blank", "title": HTTPStatus(status).phrase, "status": status,
        "code": code, "detail": detail, "instance": "/test-error",
        "requestId": "request-1", "errors": [],
    }


async def test_request_validation_is_422_and_does_not_echo_input(app):
    @app.get("/test-validation")
    async def validate(value: int = Query(...)):
        return {"value": value}

    status, headers, body = await request(app, "/test-validation")
    assert status == 422
    assert headers[b"content-type"] == b"application/problem+json"
    assert body["code"] == "REQUEST_VALIDATION_ERROR"
    assert body["title"] == "Unprocessable Content"
    assert body["requestId"] == "request-1"
    assert body["instance"] == "/test-validation"
    assert body["errors"] == [
        {"location": ["query", "value"], "message": "Field required", "code": "missing"}
    ]
    problem = exception_to_problem(RequestValidationError([
        {"loc": ("body", "password"), "msg": "Invalid input", "type": "invalid",
         "input": "secret", "ctx": {"private": "secret"}},
    ]))
    assert "secret" not in str(problem.model_dump())


@pytest.mark.parametrize(
    "error",
    [
        DuplicateNumberConfirmationRequiredError([
            {"cattle_number": "A1", "cattle_ids": [1, 3], "item_indexes": [0, 1]},
        ]),
        ReversalBlockedError([{"category": "weighing", "id": 7}]),
    ],
)
async def test_structured_domain_error_details_are_preserved(app, error):
    @app.get("/test-details")
    async def fail():
        raise error

    status, _, body = await request(app, "/test-details")
    assert status == 409
    assert body["errors"] == error.errors


def test_serializer_does_not_coerce_or_drop_arbitrary_detail_fields():
    error = DomainError("detail")
    error.errors = [
        {"category": "weighing", "id": 7, "extra": {"weight": Decimal("12.50")}},
    ]
    response = problem_response(
        SimpleNamespace(url=SimpleNamespace(path="/test"), state=SimpleNamespace(request_id="r")),
        error,
    )
    assert json.loads(response.body)["errors"] == [
        {"category": "weighing", "id": 7, "extra": {"weight": 12.5}},
    ]


async def test_unexpected_error_is_sanitized_logged_and_correlated(app, monkeypatch):
    logger = Mock()
    monkeypatch.setattr("bovis.api.problem_details.structlog.get_logger", lambda: logger)

    @app.get("/test-unexpected")
    async def fail():
        raise RuntimeError("private storage credentials")

    status, headers, body = await request(app, "/test-unexpected", expected_error=RuntimeError)
    assert status == 500
    assert headers[b"x-request-id"] == b"request-1"
    assert headers[b"content-type"] == b"application/problem+json"
    assert body == {
        "type": "about:blank", "title": "Error", "status": 500, "code": "INTERNAL_ERROR",
        "detail": "An unexpected error occurred.", "requestId": "request-1",
        "instance": "/test-unexpected", "errors": [],
    }
    logger.error.assert_called_once_with(
        "unhandled_request_failure", request_id="request-1", path="/test-unexpected"
    )


@pytest.mark.parametrize("commit_fails", [False, True])
async def test_refresh_reuse_commits_before_sending_or_returns_safe_500(
    app, monkeypatch, commit_fails
):
    now = datetime(2026, 1, 1)
    clock, tokens = FixedClock(now.date(), now), FakeTokenService()
    sessions = InMemoryRefreshSessionRepository()
    for identifier, revoked in [(1, True), (2, False)]:
        await sessions.add(RefreshSession(
            id=identifier, user_id=100, token_hash=tokens.hash_refresh_token(f"token-{identifier}"),
            family_id="family", created_at=now, expires_at=now + timedelta(days=1), revoked=revoked,
        ))
    sessions.commit()
    session = AsyncMock(spec=AsyncSession)
    events = []

    async def commit():
        events.append("commit")
        if commit_fails:
            raise RuntimeError("private database failure")
        sessions.commit()

    async def rollback():
        events.append("rollback")
        sessions.rollback()

    session.commit.side_effect = commit
    session.rollback.side_effect = rollback

    async def get_uow():
        async with SQLAlchemyUnitOfWork(Mock(return_value=session)) as uow:
            yield uow

    app.dependency_overrides[dependencies.get_uow] = get_uow
    app.dependency_overrides[dependencies.get_token_service] = lambda: tokens
    app.dependency_overrides[dependencies.get_clock] = lambda: clock
    monkeypatch.setattr(dependencies, "SQLAlchemyRefreshSessionRepository", lambda _: sessions)

    def before_send(status):
        events.append("send")
        assert events == (["commit", "rollback", "send"] if commit_fails else ["commit", "send"])
        assert sessions.committed[2].revoked is not commit_fails
        assert status == (500 if commit_fails else 401)

    status, headers, body = await request(
        app, "/api/v1/auth/refresh", method="POST", body={"refresh_token": "token-1"},
        on_start=before_send, expected_error=RuntimeError if commit_fails else None,
    )
    assert status == (500 if commit_fails else 401)
    assert body["code"] == ("INTERNAL_ERROR" if commit_fails else "REFRESH_REUSE")
    assert body["detail"] == (
        "An unexpected error occurred." if commit_fails else "refresh token reused"
    )
    assert body["requestId"] == "request-1"
    assert body["instance"] == "/api/v1/auth/refresh"
    assert headers[b"x-request-id"] == b"request-1"
    assert headers[b"content-type"] == b"application/problem+json"
    session.commit.assert_awaited_once()
    if commit_fails:
        session.rollback.assert_awaited_once()
    else:
        session.rollback.assert_not_awaited()
