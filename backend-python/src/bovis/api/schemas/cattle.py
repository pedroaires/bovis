"""Pydantic request/response schemas for breed and cattle routes.

API field names use camelCase English (``cattleId``, ``cattleNumber``) while
Python identifiers stay snake_case, matching the shared naming rules.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, alias_generators


class CamelModel(BaseModel):
    """Base schema serializing snake_case Python fields as camelCase."""

    model_config = ConfigDict(alias_generator=alias_generators.to_camel, populate_by_name=True)


class BreedCreateRequest(CamelModel):
    """Explicit breed creation request."""

    name: str = Field(..., min_length=1)
    display_name: str = Field(..., min_length=1)


class BreedResponse(CamelModel):
    """Breed catalog entry response."""

    id: int
    name: str
    display_name: str
    created_at: datetime
    updated_at: datetime
    version: int


class CattleRegisterRequest(CamelModel):
    """Direct cattle registration request."""

    cattle_number: str = Field(..., min_length=1)
    breed_id: int
    registration_date: date
    birth_date: date | None = None
    notes: str | None = None
    confirm_duplicate_numbers: bool = Field(
        False,
        alias="confirm_duplicate_numbers",
        description=(
            "Explicitly acknowledge operational duplicate numbers after reviewing the 409 warning."
        ),
    )


class CattleMetadataUpdateRequest(CamelModel):
    """Optimistic metadata correction request."""

    model_config = ConfigDict(extra="forbid")
    version: int = Field(gt=0)
    birth_date: date | None = None
    notes: str | None = None


class CattleDeathRequest(CamelModel):
    """Death registration request requiring an English reason."""

    effective_date: date
    reason: str = Field(..., min_length=1)


class CattleResponse(CamelModel):
    """Cattle record response with permanent identity and lifecycle state."""

    cattle_id: int
    cattle_number: str
    breed_id: int
    origin: str
    registration_date: date
    birth_date: date | None
    status: str
    notes: str | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime
    version: int


class CattleStatusEventResponse(CamelModel):
    """Append-only lifecycle history entry."""

    id: int
    cattle_id: int
    previous_status: str | None
    new_status: str
    effective_date: date
    reason: str | None
    actor_id: int
    related_transaction_id: int | None
    created_at: datetime


__all__ = [
    "BreedCreateRequest",
    "BreedResponse",
    "CattleRegisterRequest",
    "CattleMetadataUpdateRequest",
    "CattleDeathRequest",
    "CattleResponse",
    "CattleStatusEventResponse",
]
