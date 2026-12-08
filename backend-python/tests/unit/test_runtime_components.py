"""Unit tests for request-ID middleware, redaction, and problem details."""

from unittest.mock import Mock

from fastapi import Request
from starlette.datastructures import Headers

from bovis.api.middleware import _is_valid_request_id, _select_request_id
from bovis.api.problem_details import (
    ConflictError,
    DomainError,
    ProblemDetail,
    UnauthorizedError,
    ValidationError,
    exception_to_problem,
)
from bovis.infrastructure.logging import (
    REDACTED,
    redact_database_url,
    redact_mapping,
    redact_value,
)


class TestRequestIdSelection:
    """Request IDs are reused from headers or generated when invalid."""

    def test_valid_header_request_id_is_reused(self) -> None:
        request = Mock(spec=Request)
        request.headers = Headers({"X-Request-ID": "req-123"})
        assert _select_request_id(request) == "req-123"

    def test_missing_header_generates_uuid(self) -> None:
        request = Mock(spec=Request)
        request.headers = Headers()
        generated = _select_request_id(request)
        assert len(generated) == 36
        assert _is_valid_request_id(generated)

    def test_empty_header_generates_new_id(self) -> None:
        request = Mock(spec=Request)
        request.headers = Headers({"X-Request-ID": "   "})
        generated = _select_request_id(request)
        assert generated != "   "

    def test_long_header_is_rejected(self) -> None:
        assert not _is_valid_request_id("x" * 257)

    def test_non_ascii_header_is_rejected(self) -> None:
        assert not _is_valid_request_id("id-with-é")


class TestSensitiveFieldRedaction:
    """Sensitive values are replaced before logging."""

    def test_password_is_redacted(self) -> None:
        assert redact_value("password", "secret") == REDACTED

    def test_token_is_redacted(self) -> None:
        assert redact_value("accessToken", "abc") == REDACTED

    def test_safe_value_is_preserved(self) -> None:
        assert redact_value("email", "user@example.com") == "user@example.com"

    def test_mapping_redaction(self) -> None:
        data = {"email": "user@example.com", "password": "secret", "age": 30}
        redacted = redact_mapping(data)
        assert redacted["email"] == "user@example.com"
        assert redacted["password"] == REDACTED
        assert redacted["age"] == 30

    def test_database_url_redaction(self) -> None:
        url = "postgresql+asyncpg://user:secret@localhost:5432/db"
        assert redact_database_url(url) == "postgresql+asyncpg://user:[REDACTED]@localhost:5432/db"

    def test_database_url_without_password_is_unchanged(self) -> None:
        url = "postgresql+asyncpg://user@localhost:5432/db"
        assert redact_database_url(url) == url


class TestProblemDetailMapping:
    """Exceptions map to canonical problem-detail responses."""

    def test_domain_error_maps_to_problem(self) -> None:
        error = ConflictError("cattle number in use", request_id="req-1")
        problem = exception_to_problem(error)
        assert isinstance(problem, ProblemDetail)
        assert problem.status == 409
        assert problem.code == "CONFLICT"
        assert problem.detail == "cattle number in use"
        assert problem.request_id == "req-1"

    def test_validation_error_maps_to_422(self) -> None:
        error = ValidationError("invalid weight")
        problem = exception_to_problem(error)
        assert problem.status == 422
        assert problem.code == "VALIDATION_ERROR"

    def test_unauthorized_error_maps_to_401(self) -> None:
        error = UnauthorizedError("invalid credentials")
        problem = exception_to_problem(error)
        assert problem.status == 401
        assert problem.code == "UNAUTHORIZED"

    def test_unknown_exception_maps_to_500(self) -> None:
        problem = exception_to_problem(RuntimeError("boom"), request_id="req-2")
        assert problem.status == 500
        assert problem.code == "INTERNAL_ERROR"
        assert "boom" not in problem.detail
        assert problem.request_id == "req-2"

    def test_domain_error_subclasses_must_define_codes(self) -> None:
        class CustomError(DomainError):
            status_code = 418
            error_code = "TEAPOT"
            title = "Teapot"

        error = CustomError("short and stout")
        problem = exception_to_problem(error)
        assert problem.status == 418
        assert problem.code == "TEAPOT"
