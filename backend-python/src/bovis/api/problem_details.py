"""Canonical problem-detail exception mapping.

This module defines domain-friendly exception types and maps them to the
English problem-detail JSON contract used by all API errors.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from http import HTTPStatus
from typing import Any

import structlog
from fastapi import Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException


@dataclass(frozen=True)
class ProblemDetail:
    """Standard error response body.

    Matches the RFC 7807 profile used across all ``/api/v1`` endpoints.
    """

    type: str = "about:blank"
    title: str = "Error"
    status: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "INTERNAL_ERROR"
    detail: str = "An unexpected error occurred."
    instance: str = ""
    request_id: str = ""
    errors: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        """Return the problem detail as a JSON-serializable dictionary."""
        return {
            "type": self.type,
            "title": self.title,
            "status": self.status,
            "code": self.code,
            "detail": self.detail,
            "instance": self.instance,
            "requestId": self.request_id,
            "errors": self.errors,
        }


class DomainError(Exception):
    """Base class for domain-level errors that map to problem details."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "INTERNAL_ERROR"
    title: str = "Internal error"

    def __init__(self, detail: str, *, request_id: str = "") -> None:
        super().__init__(detail)
        self.detail = detail
        self.request_id = request_id

    def to_problem(self, instance: str = "") -> ProblemDetail:
        """Convert the error to a problem detail."""
        return ProblemDetail(
            type="about:blank",
            title=self.title,
            status=self.status_code,
            code=self.error_code,
            detail=self.detail,
            instance=instance,
            request_id=self.request_id,
        )


class ConflictError(DomainError):
    """Raised when an operation conflicts with current state."""

    status_code = status.HTTP_409_CONFLICT
    error_code = "CONFLICT"
    title = "Conflict"


class NotFoundError(DomainError):
    """Raised when a referenced resource does not exist."""

    status_code = status.HTTP_404_NOT_FOUND
    error_code = "NOT_FOUND"
    title = "Not found"


class ValidationError(DomainError):
    """Raised when input fails business validation."""

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "VALIDATION_ERROR"
    title = "Validation error"


class UnauthorizedError(DomainError):
    """Raised when authentication is missing or invalid."""

    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "UNAUTHORIZED"
    title = "Unauthorized"


class ForbiddenError(DomainError):
    """Raised when the actor lacks permission."""

    status_code = status.HTTP_403_FORBIDDEN
    error_code = "FORBIDDEN"
    title = "Forbidden"


class RateLimitError(DomainError):
    """Raised when a rate limit is exceeded."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    error_code = "RATE_LIMITED"
    title = "Rate limited"


def exception_to_problem(
    exc: Exception,
    *,
    request_id: str = "",
    instance: str = "",
) -> ProblemDetail:
    """Map any exception to a problem detail.

    Known domain errors keep their status and code. Unexpected exceptions are
    mapped to a generic 500 without exposing internal details.
    """
    if isinstance(exc, DomainError):
        problem = exc.to_problem(instance=instance)
        if request_id:
            return replace(problem, request_id=request_id)
        return problem

    if isinstance(exc, RequestValidationError):
        return ProblemDetail(
            title="Unprocessable Content",
            status=422,
            code="REQUEST_VALIDATION_ERROR",
            detail="Request validation failed.",
            request_id=request_id,
            instance=instance,
            errors=[
                {"location": list(error["loc"]), "message": error["msg"], "code": error["type"]}
                for error in exc.errors()
            ],
        )
    if isinstance(exc, HTTPException):
        return ProblemDetail(
            title=HTTPStatus(exc.status_code).phrase,
            status=exc.status_code,
            code=f"HTTP_{exc.status_code}",
            detail=str(exc.detail) if isinstance(exc.detail, str) else "Request failed.",
            request_id=request_id,
            instance=instance,
        )
    return ProblemDetail(
        request_id=request_id,
        instance=instance,
    )


def problem_response(request: Request, exc: Exception) -> JSONResponse:
    """Build a JSONResponse from an exception for FastAPI exception handlers."""
    request_id = getattr(request.state, "request_id", "")
    instance = str(request.url.path) if request else ""
    problem = exception_to_problem(exc, request_id=request_id, instance=instance)
    if problem.status == 500:
        structlog.get_logger().error(
            "unhandled_request_failure",
            request_id=request_id,
            path=instance,
        )
    return JSONResponse(
        status_code=problem.status,
        content=jsonable_encoder(problem.as_dict()),
        media_type="application/problem+json",
        headers={
            "X-Request-ID": request_id,
            **((exc.headers or {}) if isinstance(exc, HTTPException) else {}),
        },
    )


__all__ = [
    "ProblemDetail",
    "DomainError",
    "ConflictError",
    "NotFoundError",
    "ValidationError",
    "UnauthorizedError",
    "ForbiddenError",
    "RateLimitError",
    "exception_to_problem",
    "problem_response",
]
