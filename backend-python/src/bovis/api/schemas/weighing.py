"""Pydantic request/response schemas for weighing routes.

API field names use camelCase English while Python identifiers stay
snake_case, matching the shared naming rules. Weights are kilograms.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field

from ..schemas.cattle import CamelModel


class WeighingCreateRequest(CamelModel):
    """Single weighing creation request."""

    cattle_id: int
    weight: float
    recorded_date: date
    description: str | None = None


class WeighingBatchItemRequest(CamelModel):
    """One item of an atomic weighing batch."""

    cattle_id: int
    weight: float
    recorded_date: date
    description: str | None = None


class WeighingBatchCreateRequest(CamelModel):
    """Atomic weighing batch request."""

    items: list[WeighingBatchItemRequest] = Field(..., min_length=1)


class WeighingUpdateRequest(CamelModel):
    """Optimistic weighing correction request."""

    version: int = Field(gt=0)
    weight: float | None = None
    recorded_date: date | None = None
    description: str | None = None


class WeighingDeleteRequest(BaseModel):
    """Optional reason for a weighing deletion."""

    reason: str | None = None


class WeighingRecordDeleteRequest(WeighingDeleteRequest):
    """Single-record deletion requires the current optimistic version."""

    version: int = Field(gt=0)


class WeighingGroupDateChangeRequest(CamelModel):
    """Bulk date change for the weighing group recorded on one date."""

    new_date: date


class WeighingResponse(CamelModel):
    """Independent weighing record response."""

    id: int
    cattle_id: int
    weight: float
    recorded_date: date
    description: str | None
    actor_id: int
    created_at: datetime
    updated_at: datetime
    version: int


class PerformanceResponse(CamelModel):
    """Single-cattle performance summary."""

    cattle_id: int
    measurement_count: int
    latest_weight: float | None
    latest_date: str | None
    previous_weight: float | None
    gmd: float | None


class GroupedSummaryResponse(CamelModel):
    """One summary row for one measured date."""

    date: str
    count: int
    average_weight: float


class HerdSummaryItemResponse(CamelModel):
    """Per-cattle performance row of the herd summary."""

    cattle_id: int
    latest_weight: float
    latest_date: str
    gmd: float | None


class HerdSummaryResponse(CamelModel):
    """Bounded per-cattle performance page."""

    total: int
    page: int
    size: int
    items: list[HerdSummaryItemResponse]


class MatrixRowResponse(CamelModel):
    """One cattle row of the weight comparison matrix."""

    cattle_id: int
    cattle_number: str
    weights: list[float | None]
    interval_gmds: list[float | None]
    average_gmd: float | None
    total_gain: float | None


class MatrixResponse(CamelModel):
    """Deterministic weight comparison matrix."""

    dates: list[date]
    rows: list[MatrixRowResponse]


class MatrixDatesRequest(CamelModel):
    """Weight comparison matrix request with distinct dates."""

    dates: list[date] = Field(..., min_length=1)
    cattle_ids: list[int] | None = None


__all__ = [
    "WeighingCreateRequest",
    "WeighingBatchItemRequest",
    "WeighingBatchCreateRequest",
    "WeighingUpdateRequest",
    "WeighingDeleteRequest",
    "WeighingGroupDateChangeRequest",
    "WeighingResponse",
    "PerformanceResponse",
    "GroupedSummaryResponse",
    "HerdSummaryItemResponse",
    "HerdSummaryResponse",
    "MatrixRowResponse",
    "MatrixResponse",
    "MatrixDatesRequest",
]
