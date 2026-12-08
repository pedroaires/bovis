"""Shared transport conventions: bounded pages, idempotency, and errors."""

from typing import Annotated, Any

from fastapi import Depends, Header, Query
from pydantic import BaseModel, Field

from bovis.api.dependencies import get_settings
from bovis.api.schemas.transaction import DuplicateNumberDetail, HistoryBlocker
from bovis.config import Settings
from bovis.domain.pagination import Pagination


class Page[T](BaseModel):
    items: list[T]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    size: int = Field(ge=1)


class ProblemResponse(BaseModel):
    type: str
    title: str
    status: int
    code: str
    detail: str
    instance: str
    request_id: str = Field(alias="requestId")
    errors: list[DuplicateNumberDetail | HistoryBlocker | dict[str, Any]]


PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    code: {
        "description": description,
        "model": ProblemResponse,
    }
    for code, description in {
        400: "Invalid business input.",
        401: "Valid access credentials required.",
        403: "Actor is not authorized.",
        404: "Referenced resource not found.",
        409: "State, version, uniqueness, or idempotency conflict.",
        422: "Invalid request shape or filter.",
        429: "Rate limit exceeded.",
        500: "Unexpected server failure.",
    }.items()
}


def get_pagination(
    settings: Annotated[Settings, Depends(get_settings)],
    page: Annotated[int, Query(ge=1, description="One-based page number.")] = 1,
    size: Annotated[
        int | None,
        Query(
            ge=1,
            description=(
                "Page size; defaults to configured size and is capped at configured maximum."
            ),
        ),
    ] = None,
) -> Pagination:
    return Pagination(
        page=page,
        size=size if size is not None else settings.default_page_size,
        max_size=settings.max_page_size,
    )


PageParams = Annotated[Pagination, Depends(get_pagination)]
IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=255,
        pattern=r".*\S.*",
        description="Replay key scoped to authenticated user and operation.",
    ),
]
