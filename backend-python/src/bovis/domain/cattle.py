"""Cattle domain models, value objects, and policies.

Pure Python entities for the breed catalog and cattle registry. These models
enforce identity, lifecycle, and archival invariants without infrastructure
imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

from .errors import DomainError, ValidationError
from .primitives import normalize_name


class CattleOrigin(StrEnum):
    """How cattle entered the registry."""

    DIRECT_REGISTRATION = "DIRECT_REGISTRATION"
    PURCHASE = "PURCHASE"


class CattleStatus(StrEnum):
    """Lifecycle status values for cattle."""

    ON_FARM = "ON_FARM"
    SOLD = "SOLD"
    DEAD = "DEAD"
    REMOVED = "REMOVED"


class CattleError(DomainError):
    """Base class for cattle-domain errors."""

    code: str = "CATTLE_ERROR"


class BreedNotFoundError(CattleError):
    """Raised when a referenced breed does not exist."""

    code: str = "BREED_NOT_FOUND"


class BreedInUseError(CattleError):
    """Raised when a breed is referenced by cattle and cannot be removed."""

    code: str = "BREED_IN_USE"


class CattleNotFoundError(CattleError):
    """Raised when a referenced cattle record does not exist."""

    code: str = "CATTLE_NOT_FOUND"


class CattleNumberConflictError(CattleError):
    """Raised when an operational cattle number is already in use."""

    code: str = "CATTLE_NUMBER_CONFLICT"


class InvalidLifecycleTransitionError(CattleError):
    """Raised when a lifecycle transition is not allowed."""

    code: str = "INVALID_LIFECYCLE_TRANSITION"


class StaleVersionError(CattleError):
    """Raised when an optimistic version check fails."""

    code: str = "STALE_VERSION"


def normalize_breed_name(value: str) -> str:
    """Normalize a breed name for stable comparison.

    Args:
        value: Raw breed name.

    Returns:
        Normalized breed name.

    Raises:
        ValidationError: When normalization produces an empty string.
    """
    return normalize_name(value)


@dataclass
class Breed:
    """Explicit breed catalog entry."""

    id: int
    name: str
    display_name: str
    created_at: datetime
    updated_at: datetime
    version: int = 1

    def __post_init__(self) -> None:
        """Validate invariants after construction."""
        if self.id < 1:
            raise ValidationError("breed id must be positive")
        if not self.name:
            raise ValidationError("breed name is required")
        if not self.display_name or not self.display_name.strip():
            raise ValidationError("breed display name is required")
        if self.version < 1:
            raise ValidationError("version must be positive")

    def update(self, *, display_name: str | None = None) -> None:
        """Update mutable breed metadata."""
        if display_name is not None:
            if not display_name.strip():
                raise ValidationError("display name cannot be empty")
            self.display_name = display_name.strip()
        self.version += 1

    def public_dict(self) -> dict[str, object]:
        """Return public breed fields as a dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "display_name": self.display_name,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "version": self.version,
        }


@dataclass
class CattleStatusEvent:
    """Append-only lifecycle transition event for cattle."""

    id: int
    cattle_id: int
    new_status: CattleStatus
    effective_date: date
    actor_id: int
    created_at: datetime
    previous_status: CattleStatus | None = None
    reason: str | None = None
    related_transaction_id: int | None = None

    def __post_init__(self) -> None:
        """Validate invariants after construction."""
        if self.id < 1:
            raise ValidationError("status event id must be positive")
        if self.cattle_id < 1:
            raise ValidationError("cattle id must be positive")
        if not self.new_status:
            raise ValidationError("new status is required")
        if self.actor_id < 1:
            raise ValidationError("actor id must be positive")
        if self.reason is not None and not self.reason.strip():
            raise ValidationError("reason cannot be empty when provided")

    def to_dict(self) -> dict[str, object]:
        """Return the event as a plain dictionary."""
        return {
            "id": self.id,
            "cattle_id": self.cattle_id,
            "previous_status": self.previous_status.value if self.previous_status else None,
            "new_status": self.new_status.value,
            "effective_date": self.effective_date.isoformat(),
            "reason": self.reason,
            "actor_id": self.actor_id,
            "related_transaction_id": self.related_transaction_id,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class Cattle:
    """One retained animal record with permanent identity."""

    id: int
    cattle_number: str
    breed_id: int
    origin: CattleOrigin
    registration_date: date
    status: CattleStatus
    created_at: datetime
    updated_at: datetime
    version: int
    birth_date: date | None = None
    notes: str | None = None
    archived_at: datetime | None = None
    status_events: list[CattleStatusEvent] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Validate invariants after construction."""
        if self.id < 1:
            raise ValidationError("cattle id must be positive")
        if not self.cattle_number or not self.cattle_number.strip():
            raise ValidationError("cattle number is required")
        if self.breed_id < 1:
            raise ValidationError("breed id must be positive")
        if not self.origin:
            raise ValidationError("cattle origin is required")
        if not self.status:
            raise ValidationError("cattle status is required")
        if self.version < 1:
            raise ValidationError("version must be positive")

    @classmethod
    def register_directly(
        cls,
        *,
        cattle_id: int,
        cattle_number: str,
        breed_id: int,
        registration_date: date,
        actor_id: int,
        notes: str | None = None,
        birth_date: date | None = None,
        event_id: int,
        created_at: datetime,
    ) -> Cattle:
        """Create new on-farm cattle from a direct registration."""
        cattle_number = cattle_number.strip()
        if not cattle_number:
            raise ValidationError("cattle number is required")
        if breed_id < 1:
            raise ValidationError("breed id must be positive")
        event = CattleStatusEvent(
            id=event_id,
            cattle_id=cattle_id,
            previous_status=None,
            new_status=CattleStatus.ON_FARM,
            effective_date=registration_date,
            reason="direct registration",
            actor_id=actor_id,
            created_at=created_at,
        )
        return cls(
            id=cattle_id,
            cattle_number=cattle_number,
            breed_id=breed_id,
            origin=CattleOrigin.DIRECT_REGISTRATION,
            registration_date=registration_date,
            status=CattleStatus.ON_FARM,
            notes=notes,
            birth_date=birth_date,
            created_at=created_at,
            updated_at=created_at,
            version=1,
            status_events=[event],
        )

    def is_operational(self) -> bool:
        """Return True when the record owns its operational number."""
        return self.status == CattleStatus.ON_FARM and self.archived_at is None

    def update_metadata(
        self,
        *,
        version: int,
        notes: str | None = None,
        birth_date: date | None = None,
    ) -> None:
        """Update mutable cattle metadata.

        Lifecycle status, origin, breed reference, and archival state are not
        changed through this method.
        """
        if version != self.version:
            raise StaleVersionError("stale version")
        if birth_date is not None:
            self.birth_date = birth_date
        if notes is not None:
            self.notes = notes if notes.strip() else None
        self.version += 1

    def mark_dead(
        self,
        *,
        effective_date: date,
        reason: str,
        actor_id: int,
        event_id: int,
    ) -> CattleStatusEvent:
        """Mark cattle as dead and append a status event."""
        if self.status != CattleStatus.ON_FARM:
            raise InvalidLifecycleTransitionError("only on-farm cattle can be marked dead")
        if not reason or not reason.strip():
            raise ValidationError("reason is required")
        event = CattleStatusEvent(
            id=event_id,
            cattle_id=self.id,
            previous_status=self.status,
            new_status=CattleStatus.DEAD,
            effective_date=effective_date,
            reason=reason.strip(),
            actor_id=actor_id,
            created_at=self.updated_at,
        )
        self.status = CattleStatus.DEAD
        self.status_events.append(event)
        self.version += 1
        return event

    def archive(self, *, archived_at: datetime) -> None:
        """Archive the cattle record without changing lifecycle status."""
        self.archived_at = archived_at

    def public_dict(self) -> dict[str, object]:
        """Return public cattle fields as a dictionary."""
        return {
            "cattle_id": self.id,
            "cattle_number": self.cattle_number,
            "breed_id": self.breed_id,
            "origin": self.origin.value,
            "registration_date": self.registration_date.isoformat(),
            "birth_date": self.birth_date.isoformat() if self.birth_date else None,
            "status": self.status.value,
            "notes": self.notes,
            "archived_at": self.archived_at.isoformat() if self.archived_at else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "version": self.version,
        }


__all__ = [
    "CattleOrigin",
    "CattleStatus",
    "CattleError",
    "BreedNotFoundError",
    "BreedInUseError",
    "CattleNotFoundError",
    "CattleNumberConflictError",
    "InvalidLifecycleTransitionError",
    "StaleVersionError",
    "normalize_breed_name",
    "Breed",
    "CattleStatusEvent",
    "Cattle",
]
