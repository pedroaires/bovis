"""Common problem response and structured error details."""

from typing import Any

from pydantic import BaseModel, Field


class DuplicateNumberDetail(BaseModel):
    cattle_number: str
    cattle_ids: list[int]
    item_indexes: list[int]


class HistoryBlocker(BaseModel):
    category: str
    id: int


class ProblemResponse(BaseModel):
    type: str
    title: str
    status: int
    code: str
    detail: str
    instance: str
    request_id: str = Field(alias="requestId")
    errors: list[DuplicateNumberDetail | HistoryBlocker | dict[str, Any]]
