"""API-boundary error mapping and the single problem response serializer."""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

import structlog
from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from bovis.domain.errors import DomainError

from .schemas.errors import ProblemResponse

DOMAIN_STATUS = {
    "AUTHENTICATION_FAILED": 401,
    "REFRESH_REUSE": 401,
    "NOT_PERMITTED": 403,
    "USER_NOT_FOUND": 404,
    "EMAIL_IN_USE": 409,
    "RATE_LIMITED": 429,
    "BREED_NOT_FOUND": 404,
    "CATTLE_NOT_FOUND": 404,
    "CATTLE_NUMBER_CONFLICT": 409,
    "TRANSACTION_CONFLICT": 409,
    "TRANSACTION_NOT_FOUND": 404,
    "REVERSAL_BLOCKED": 409,
    "DUPLICATE_CATTLE_NUMBER_CONFIRMATION_REQUIRED": 409,
    "BREED_IN_USE": 409,
    "STALE_VERSION": 409,
    "INVALID_LIFECYCLE_TRANSITION": 409,
    "LIFECYCLE_DATE_CONFLICT": 409,
    "MEDICATION_NOT_FOUND": 404,
    "MEDICATION_NAME_CONFLICT": 409,
    "TREATMENT_NOT_FOUND": 404,
    "WEIGHING_NOT_FOUND": 404,
    "DUPLICATE_DAILY_WEIGHING": 409,
    "BATCH_VALIDATION_FAILED": 400,
    # Business validation is 400; request-shape validation is 422.
    "VALIDATION_ERROR": 400,
}


def make_problem(
    *,
    status: int,
    code: str,
    detail: str,
    request_id: str = "",
    instance: str = "",
    title: str | None = None,
    errors: list[dict[str, Any]] | None = None,
) -> ProblemResponse:
    """Build a trusted API problem without coercing structured domain details."""
    return ProblemResponse.model_construct(
        type="about:blank",
        title=title if title is not None else HTTPStatus(status).phrase,
        status=status,
        code=code,
        detail=detail,
        instance=instance,
        request_id=request_id,
        errors=errors if errors is not None else [],
    )


def exception_to_problem(
    exc: Exception,
    *,
    request_id: str = "",
    instance: str = "",
) -> ProblemResponse:
    """Map exceptions without leaking unexpected errors or validation inputs."""
    if isinstance(exc, DomainError):
        return make_problem(
            status=DOMAIN_STATUS.get(exc.code, 400),
            code=exc.code,
            detail=str(exc),
            errors=getattr(exc, "errors", []),
            request_id=request_id,
            instance=instance,
        )
    if isinstance(exc, RequestValidationError):
        return make_problem(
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
        return make_problem(
            status=exc.status_code,
            code=f"HTTP_{exc.status_code}",
            detail=exc.detail if isinstance(exc.detail, str) else "Request failed.",
            request_id=request_id,
            instance=instance,
        )
    return make_problem(
        status=500,
        title="Error",
        code="INTERNAL_ERROR",
        detail="An unexpected error occurred.",
        request_id=request_id,
        instance=instance,
    )


def problem_response(request: Request, exc: Exception | ProblemResponse) -> JSONResponse:
    """Serialize exceptions and explicit outcomes through the same response path."""
    request_id = getattr(request.state, "request_id", "")
    instance = str(request.url.path)
    if isinstance(exc, ProblemResponse):
        problem = exc.model_copy(update={"request_id": request_id, "instance": instance})
    else:
        problem = exception_to_problem(exc, request_id=request_id, instance=instance)
    if problem.status == 500:
        structlog.get_logger().error(
            "unhandled_request_failure",
            request_id=request_id,
            path=instance,
        )
    return JSONResponse(
        status_code=problem.status,
        content=jsonable_encoder(problem.model_dump(by_alias=True)),
        media_type="application/problem+json",
        headers={
            "X-Request-ID": request_id,
            **((exc.headers or {}) if isinstance(exc, HTTPException) else {}),
        },
    )


__all__ = ["make_problem", "exception_to_problem", "problem_response"]
