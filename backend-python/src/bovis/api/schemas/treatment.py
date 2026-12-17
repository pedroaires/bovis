"""Pydantic request/response schemas for medication and treatment routes.

API field names use camelCase English while Python identifiers stay
snake_case, matching the shared naming rules. Dosages are decimal quantities
with their unit; dates are calendar dates.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from ..schemas.cattle import CamelModel


class MedicationCreateRequest(CamelModel):
    """Explicit medication creation request."""

    name: str = Field(..., min_length=1)
    display_name: str = Field(..., min_length=1)
    notes: str | None = None


class MedicationUpdateRequest(CamelModel):
    """Medication catalog metadata update request."""

    version: int = Field(gt=0)
    display_name: str | None = None
    notes: str | None = None
    active: bool | None = None


class MedicationResponse(CamelModel):
    """Medication catalog entry response."""

    id: int
    name: str
    display_name: str
    active: bool
    notes: str | None
    created_at: datetime
    updated_at: datetime
    version: int


class TreatmentItemRequest(CamelModel):
    """One medication administration within a treatment request."""

    medication_id: int
    dosage: Decimal = Field(..., gt=0, lt=10000000, allow_inf_nan=False)
    unit: str = Field(..., min_length=1)
    route: str | None = None
    notes: str | None = None


class TreatmentCreateRequest(CamelModel):
    """Structured treatment creation request requiring at least one item."""

    cattle_id: int
    administration_date: date
    description: str = Field(..., min_length=1)
    veterinarian: str | None = None
    withdrawal_date: date | None = None
    items: list[TreatmentItemRequest] = Field(default_factory=list)


class TreatmentUpdateRequest(CamelModel):
    """Optimistic treatment correction request."""

    version: int = Field(gt=0)
    administration_date: date | None = None
    description: str | None = None
    veterinarian: str | None = None
    withdrawal_date: date | None = None
    items: list[TreatmentItemRequest] | None = None


class TreatmentDeleteRequest(BaseModel):
    """Required reason for a treatment physical deletion."""

    reason: str = Field(..., min_length=1)


class TreatmentItemResponse(CamelModel):
    """One medication administration within a treatment response."""

    id: int
    treatment_id: int
    medication_id: int
    dosage: Decimal
    unit: str
    route: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class TreatmentResponse(CamelModel):
    """Structured treatment record response including items."""

    id: int
    cattle_id: int
    administration_date: date
    description: str
    veterinarian: str | None
    withdrawal_date: date | None
    actor_id: int
    created_at: datetime
    updated_at: datetime
    version: int
    items: list[TreatmentItemResponse]


class TreatmentHistoryResponse(CamelModel):
    """Reverse-chronological history page, ordered by administration date then ID."""

    items: list[TreatmentResponse]
    total: int
    page: int
    size: int


__all__ = [
    "MedicationCreateRequest",
    "MedicationUpdateRequest",
    "MedicationResponse",
    "TreatmentItemRequest",
    "TreatmentCreateRequest",
    "TreatmentUpdateRequest",
    "TreatmentDeleteRequest",
    "TreatmentItemResponse",
    "TreatmentResponse",
    "TreatmentHistoryResponse",
]
