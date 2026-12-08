"""Medication catalog and treatment domain models and policies.

Pure Python entities for the explicit medication catalog and structured,
auditable cattle treatment records. Treatments are independent from body-
weight measurements: nothing here references weighing concepts.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .cattle import StaleVersionError
from .errors import DomainError, ValidationError
from .lifecycle import LifecycleDateConflictError, LifecycleTimeline
from .primitives import normalize_name


class TreatmentError(DomainError):
    """Base class for treatment-domain errors."""

    code: str = "TREATMENT_ERROR"


class MedicationNotFoundError(TreatmentError):
    """Raised when a referenced medication does not exist."""

    code: str = "MEDICATION_NOT_FOUND"


class MedicationNameConflictError(TreatmentError):
    """Raised when a medication name already exists in the catalog."""

    code: str = "MEDICATION_NAME_CONFLICT"


class TreatmentNotFoundError(TreatmentError):
    """Raised when a referenced treatment does not exist."""

    code: str = "TREATMENT_NOT_FOUND"


def normalize_medication_name(value: str) -> str:
    """Normalize a medication name for stable comparison.

    Args:
        value: Raw medication name.

    Returns:
        Normalized medication name.

    Raises:
        ValidationError: When normalization produces an empty string.
    """
    return normalize_name(value)


def normalize_dosage(value: Decimal) -> Decimal:
    """Validate and quantize a positive medication dosage.

    Args:
        value: Raw decimal dosage.

    Returns:
        Quantized positive dosage with three decimal places.

    Raises:
        ValidationError: When the dosage is zero or negative.
    """
    if not value.is_finite() or value <= 0 or value >= Decimal("10000000"):
        raise ValidationError("dosage must be finite, positive, and below 10000000")
    try:
        dosage = value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValidationError("dosage cannot be represented") from exc
    if dosage <= 0 or dosage >= Decimal("10000000"):
        raise ValidationError("rounded dosage must be between 0.001 and 9999999.999")
    return dosage


@dataclass
class Medication:
    """Explicit medication catalog entry."""

    id: int
    name: str
    display_name: str
    created_at: datetime
    updated_at: datetime
    active: bool = True
    notes: str | None = None
    version: int = 1

    def __post_init__(self) -> None:
        """Validate invariants after construction."""
        if self.id < 1:
            raise ValidationError("medication id must be positive")
        if not self.name:
            raise ValidationError("medication name is required")
        if not self.display_name or not self.display_name.strip():
            raise ValidationError("medication display name is required")
        if self.version < 1:
            raise ValidationError("version must be positive")

    def update(
        self,
        *,
        display_name: str | None = None,
        notes: str | None = None,
        active: bool | None = None,
    ) -> None:
        """Update mutable medication catalog metadata."""
        if display_name is not None:
            if not display_name.strip():
                raise ValidationError("display name cannot be empty")
            self.display_name = display_name.strip()
        if notes is not None:
            self.notes = notes if notes.strip() else None
        if active is not None:
            self.active = active
        self.version += 1

    def public_dict(self) -> dict[str, object]:
        """Return public medication fields as a dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "display_name": self.display_name,
            "active": self.active,
            "notes": self.notes,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "version": self.version,
        }


@dataclass
class TreatmentItem:
    """One medication administration inside a treatment."""

    id: int
    treatment_id: int
    medication_id: int
    dosage: Decimal
    unit: str
    created_at: datetime
    updated_at: datetime
    route: str | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        """Validate invariants after construction."""
        if self.id < 1:
            raise ValidationError("treatment item id must be positive")
        if self.treatment_id < 1:
            raise ValidationError("treatment id must be positive")
        if self.medication_id < 1:
            raise ValidationError("medication reference is required")
        self.dosage = normalize_dosage(self.dosage)
        if not self.unit or not self.unit.strip():
            raise ValidationError("unit is required")
        self.unit = self.unit.strip()

    def public_dict(self) -> dict[str, object]:
        """Return public treatment-item fields as a dictionary."""
        return {
            "id": self.id,
            "treatment_id": self.treatment_id,
            "medication_id": self.medication_id,
            "dosage": self.dosage,
            "unit": self.unit,
            "route": self.route,
            "notes": self.notes,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


def validate_treatment_items(items: Sequence[TreatmentItem]) -> None:
    """Require at least one medication item per treatment.

    Raises:
        ValidationError: When the item list is empty.
    """
    if not items:
        raise ValidationError("at least one medication item is required")


@dataclass
class Treatment:
    """Structured, auditable cattle treatment record."""

    id: int
    cattle_id: int
    administration_date: date
    description: str
    actor_id: int
    created_at: datetime
    updated_at: datetime
    version: int
    veterinarian: str | None = None
    withdrawal_date: date | None = None
    items: list[TreatmentItem] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Validate invariants after construction."""
        if self.id < 1:
            raise ValidationError("treatment id must be positive")
        if self.cattle_id < 1:
            raise ValidationError("cattle id must be positive")
        if not self.description or not self.description.strip():
            raise ValidationError("treatment description is required")
        if self.actor_id < 1:
            raise ValidationError("actor id must be positive")
        if self.version < 1:
            raise ValidationError("version must be positive")
        validate_treatment_items(self.items)

    def update(
        self,
        *,
        version: int,
        description: str | None = None,
        veterinarian: str | None = None,
        withdrawal_date: date | None = None,
        items: Sequence[TreatmentItem] | None = None,
    ) -> None:
        """Correct mutable treatment fields using an optimistic version."""
        if version != self.version:
            raise StaleVersionError("stale version")
        if items is not None:
            validate_treatment_items(items)
        if description is not None:
            if not description.strip():
                raise ValidationError("description cannot be empty")
            self.description = description.strip()
        if veterinarian is not None:
            self.veterinarian = veterinarian if veterinarian.strip() else None
        if withdrawal_date is not None:
            self.withdrawal_date = withdrawal_date
        if items is not None:
            self.items = list(items)
        self.version += 1

    def public_dict(self) -> dict[str, object]:
        """Return public treatment fields including items as dictionaries."""
        return {
            "id": self.id,
            "cattle_id": self.cattle_id,
            "administration_date": self.administration_date.isoformat(),
            "description": self.description,
            "veterinarian": self.veterinarian,
            "withdrawal_date": (self.withdrawal_date.isoformat() if self.withdrawal_date else None),
            "actor_id": self.actor_id,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "version": self.version,
            "items": [item.public_dict() for item in self.items],
        }


def validate_administration_date(value: date, *, current_date: date) -> None:
    """Reject administration dates in the future.

    Raises:
        ValidationError: When the date is after the current business date.
    """
    if value > current_date:
        raise ValidationError("administration date cannot be in the future")


def validate_administration_against_timeline(
    timeline: LifecycleTimeline,
    administration_date: date,
) -> None:
    """Require the administration date to fall inside an on-farm period.

    Current lifecycle status does not matter: a backdated treatment inside an
    earlier on-farm period is valid even for sold, dead, or removed cattle.

    Raises:
        LifecycleDateConflictError: When the date is outside every on-farm
            interval.
    """
    if not timeline.is_on_farm_at(administration_date):
        raise LifecycleDateConflictError(
            "administration date is outside an on-farm period",
        )


__all__ = [
    "TreatmentError",
    "MedicationNotFoundError",
    "MedicationNameConflictError",
    "TreatmentNotFoundError",
    "normalize_medication_name",
    "normalize_dosage",
    "Medication",
    "TreatmentItem",
    "validate_treatment_items",
    "Treatment",
    "validate_administration_date",
    "validate_administration_against_timeline",
]
