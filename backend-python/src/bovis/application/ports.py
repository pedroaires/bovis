"""Application ports (protocols) implemented by infrastructure adapters.

These protocols intentionally import no FastAPI, SQLAlchemy, or PostgreSQL
modules so that domain and application layers remain pure.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol, TypeVar, runtime_checkable

from bovis.domain.audit import AuditEvent
from bovis.domain.cattle import CattleOrigin, CattleStatus
from bovis.domain.treatment import TreatmentItem as DomainTreatmentItem

T = TypeVar("T")


class User(Protocol):
    """Identity aggregate root interface used by application use cases."""

    id: int
    email: str
    normalized_email: str
    display_name: str
    password_hash: str
    is_admin: bool
    active: bool
    created_at: datetime
    updated_at: datetime
    version: int

    def disable(self) -> None:
        """Mark the account as inactive."""
        ...

    def enable(self) -> None:
        """Mark the account as active."""
        ...

    def update(
        self,
        *,
        display_name: str | None = None,
        is_admin: bool | None = None,
    ) -> None:
        """Update mutable account metadata."""
        ...

    def can_login(self) -> bool:
        """Return True when the account is allowed to authenticate."""
        ...

    def public_dict(self) -> dict[str, object]:
        """Return public account fields as a dictionary."""
        ...


class RefreshSession(Protocol):
    """Refresh-session aggregate root interface used by application use cases."""

    id: int
    user_id: int
    token_hash: str
    family_id: str
    revoked: bool
    rotated_at: datetime | None
    expires_at: datetime
    created_at: datetime

    def revoke(self, *, rotated_at: datetime | None = None) -> None:
        """Mark this session as revoked."""
        ...

    def is_expired(self, now: datetime) -> bool:
        """Return True when the session has passed its expiry."""
        ...

    def is_usable(self, now: datetime) -> bool:
        """Return True when the session can be used for refresh or logout."""
        ...


class Breed(Protocol):
    """Breed catalog entry interface used by application use cases."""

    id: int
    name: str
    display_name: str
    created_at: datetime
    updated_at: datetime
    version: int

    def update(self, *, display_name: str | None = None) -> None:
        """Update mutable breed metadata."""
        ...

    def public_dict(self) -> dict[str, object]:
        """Return public breed fields as a dictionary."""
        ...


class CattleStatusEvent(Protocol):
    """Lifecycle transition event interface used by application use cases."""

    id: int
    cattle_id: int
    previous_status: CattleStatus | None
    new_status: CattleStatus
    effective_date: date
    reason: str | None
    actor_id: int
    related_transaction_id: int | None
    created_at: datetime

    def to_dict(self) -> dict[str, object]:
        """Return the event as a plain dictionary."""
        ...


class Cattle(Protocol):
    """Cattle aggregate root interface used by application use cases."""

    id: int
    cattle_number: str
    breed_id: int
    origin: CattleOrigin
    registration_date: date
    birth_date: date | None
    status: CattleStatus
    notes: str | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime
    version: int

    def is_operational(self) -> bool:
        """Return True when the record owns its operational number."""
        ...

    def update_metadata(
        self,
        *,
        version: int,
        notes: str | None = None,
        birth_date: date | None = None,
    ) -> None:
        """Update mutable cattle metadata."""
        ...

    def mark_dead(
        self,
        *,
        effective_date: date,
        reason: str,
        actor_id: int,
        event_id: int,
    ) -> CattleStatusEvent:
        """Mark cattle as dead and append a status event."""
        ...

    def archive(self, *, archived_at: datetime) -> None:
        """Archive the cattle record without changing lifecycle status."""
        ...

    def public_dict(self) -> dict[str, object]:
        """Return public cattle fields as a dictionary."""
        ...


@runtime_checkable
class Repository(Protocol[T]):
    """Generic repository for aggregate roots."""

    async def get(self, entity_id: int) -> T | None:
        """Return the entity with the given permanent identifier."""
        ...

    async def add(self, entity: T) -> None:
        """Stage a new entity for persistence."""
        ...

    async def list(self) -> list[T]:
        """Return all staged/tracked entities."""
        ...


@runtime_checkable
class Clock(Protocol):
    """Abstract time source."""

    def current_date(self) -> date:
        """Return the current business date."""
        ...

    def now(self) -> datetime:
        """Return the current datetime."""
        ...


@runtime_checkable
class Identifier(Protocol):
    """Deterministic or random identifier generator."""

    def next_id(self) -> int:
        """Return a new unique permanent identifier."""
        ...


@runtime_checkable
class PasswordHasher(Protocol):
    """Password hashing and verification port."""

    def hash(self, password: str) -> str:
        """Return a hash of the plaintext password."""
        ...

    def verify(self, password: str, hashed: str) -> bool:
        """Return True if the password matches the hash."""
        ...


@runtime_checkable
class TokenService(Protocol):
    """Access and refresh token port."""

    def encode_access_token(self, user_id: int, is_admin: bool) -> str:
        """Return a signed access token."""
        ...

    def decode_access_token(self, token: str) -> dict[str, Any] | None:
        """Decode an access token or return None if invalid."""
        ...

    def create_refresh_token(self) -> str:
        """Return a new opaque refresh token value."""
        ...

    def hash_refresh_token(self, token: str) -> str:
        """Return a deterministic hash of a refresh token for storage."""
        ...


@runtime_checkable
class UserRepository(Protocol):
    """Persistence port for user accounts."""

    async def get(self, user_id: int) -> User | None:
        """Return the user with the given permanent identifier."""
        ...

    async def get_by_normalized_email(self, normalized_email: str) -> User | None:
        """Return the user with the given normalized email, if any."""
        ...

    async def add(self, user: User) -> None:
        """Stage a new user for persistence."""
        ...

    async def list(self) -> list[User]:
        """Return all users."""
        ...


@runtime_checkable
class RefreshSessionRepository(Protocol):
    """Persistence port for rotating refresh-token sessions."""

    async def get(self, session_id: int) -> RefreshSession | None:
        """Return the session with the given permanent identifier."""
        ...

    async def get_by_token_hash(self, token_hash: str) -> RefreshSession | None:
        """Return the session with the given token hash, if any."""
        ...

    async def add(self, session: RefreshSession) -> None:
        """Stage a new session for persistence."""
        ...

    async def list_by_family(self, family_id: str) -> list[RefreshSession]:
        """Return all sessions in the given family."""
        ...


@runtime_checkable
class BreedRepository(Protocol):
    """Persistence port for the breed catalog."""

    async def get(self, breed_id: int) -> Breed | None:
        """Return the breed with the given permanent identifier."""
        ...

    async def get_by_name(self, name: str) -> Breed | None:
        """Return the breed with the given normalized name, if any."""
        ...

    async def add(self, breed: Breed) -> None:
        """Stage a new breed for persistence."""
        ...

    async def list(self) -> list[Breed]:
        """Return all breeds."""
        ...

    async def delete(self, breed_id: int) -> None:
        """Remove a breed from the catalog."""
        ...


@runtime_checkable
class CattleRepository(Protocol):
    """Persistence port for retained cattle records."""

    async def get(self, cattle_id: int) -> Cattle | None:
        """Return the cattle with the given permanent identifier."""
        ...

    async def get_by_number_and_operational(self, cattle_number: str) -> Cattle | None:
        """Return the operational cattle with the given number, if any."""
        ...

    async def list_operational_by_number(self, cattle_number: str) -> list[Cattle]:
        """Return every operational match in permanent-ID order."""
        ...

    async def add(self, cattle: Cattle) -> None:
        """Stage a new cattle record for persistence."""
        ...

    async def search(
        self,
        *,
        cattle_number: str | None = None,
        breed_id: int | None = None,
        status: CattleStatus | None = None,
        origin: CattleOrigin | None = None,
        archived: bool | None = None,
    ) -> list[Cattle]:
        """Return matching cattle using deterministic ordering."""
        ...

    async def count_by_breed_id(self, breed_id: int) -> int:
        """Return the number of cattle referencing the breed."""
        ...

    async def list_all(self) -> list[Cattle]:
        """Return all cattle."""
        ...


@runtime_checkable
class CattleStatusEventRepository(Protocol):
    """Persistence port for cattle lifecycle status events."""

    async def get(self, event_id: int) -> CattleStatusEvent | None:
        """Return the event with the given permanent identifier."""
        ...

    async def add(self, event: CattleStatusEvent) -> None:
        """Stage a new status event for persistence."""
        ...

    async def list_by_cattle(self, cattle_id: int) -> list[CattleStatusEvent]:
        """Return all status events for a cattle in deterministic order."""
        ...


class Weighing(Protocol):
    """Independent weighing measurement interface used by application use cases."""

    id: int
    cattle_id: int
    weight: Decimal
    recorded_date: date
    description: str | None
    actor_id: int
    created_at: datetime
    updated_at: datetime
    version: int

    def update(
        self,
        *,
        version: int,
        weight: Decimal | None = None,
        description: str | None = None,
    ) -> None:
        """Correct mutable weighing fields using an optimistic version."""
        ...

    def public_dict(self) -> dict[str, object]:
        """Return public weighing fields as a dictionary."""
        ...


@runtime_checkable
class WeighingRepository(Protocol):
    """Persistence port for independent weighing records."""

    async def grouped_summary_page(
        self, *, offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]:
        """Aggregate all measurements per date, then page groups newest first."""
        ...

    async def get(self, weighing_id: int) -> Weighing | None:
        """Return the weighing with the given permanent identifier."""
        ...

    async def add(self, weighing: Weighing) -> None:
        """Stage a new weighing for persistence."""
        ...

    async def delete(self, weighing_id: int) -> None:
        """Remove a weighing from persistence."""
        ...

    async def get_by_cattle_and_date(self, cattle_id: int, recorded_date: date) -> Weighing | None:
        """Return the weighing for one cattle and calendar date, if any."""
        ...

    async def list_by_cattle(self, cattle_id: int) -> list[Weighing]:
        """Return all weighings for one cattle ordered by date."""
        ...

    async def list_by_date(self, recorded_date: date) -> list[Weighing]:
        """Return all weighings recorded on one date ordered by cattle ID."""
        ...

    async def list_by_cattle_ids_and_dates(
        self,
        cattle_ids: Sequence[int],
        dates: Sequence[date],
    ) -> list[Weighing]:
        """Return weighings for the given cattle and dates in one query."""
        ...

    async def list_latest_per_cattle(self) -> list[Weighing]:
        """Return one latest weighing per cattle with any measurement."""
        ...

    async def list_previous_per_cattle(self) -> list[Weighing]:
        """Return one second-latest weighing per cattle with two or more."""
        ...

    async def list_all(self, limit: int) -> list[Weighing]:
        """Return up to ``limit`` weighings ordered by date and identifier."""
        ...


class Medication(Protocol):
    """Medication catalog entry interface used by application use cases."""

    id: int
    name: str
    display_name: str
    active: bool
    notes: str | None
    created_at: datetime
    updated_at: datetime
    version: int

    def update(
        self,
        *,
        display_name: str | None = None,
        notes: str | None = None,
        active: bool | None = None,
    ) -> None:
        """Update mutable medication catalog metadata."""
        ...

    def public_dict(self) -> dict[str, object]:
        """Return public medication fields as a dictionary."""
        ...


class TreatmentItem(Protocol):
    """One medication administration inside a treatment."""

    id: int
    treatment_id: int
    medication_id: int
    dosage: Decimal
    unit: str
    route: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime

    def public_dict(self) -> dict[str, object]:
        """Return public treatment-item fields as a dictionary."""
        ...


class Treatment(Protocol):
    """Structured treatment record interface used by application use cases."""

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
    items: list[Any]

    def update(
        self,
        *,
        version: int,
        description: str | None = None,
        veterinarian: str | None = None,
        withdrawal_date: date | None = None,
    ) -> None:
        """Correct mutable treatment fields using an optimistic version."""
        ...

    def public_dict(self) -> dict[str, object]:
        """Return public treatment fields including items as dictionaries."""
        ...


@runtime_checkable
class MedicationRepository(Protocol):
    """Persistence port for the medication catalog."""

    async def get(self, medication_id: int) -> Medication | None:
        """Return the medication with the given permanent identifier."""
        ...

    async def get_by_name(self, name: str) -> Medication | None:
        """Return the medication with the given normalized name, if any."""
        ...

    async def add(self, medication: Medication) -> None:
        """Stage a new medication for persistence."""
        ...

    async def list(self) -> list[Medication]:
        """Return all medications."""
        ...


@runtime_checkable
class TreatmentRepository(Protocol):
    """Persistence port for structured treatment records."""

    async def get(self, treatment_id: int) -> Treatment | None:
        """Return the treatment with the given permanent identifier."""
        ...

    async def add(self, treatment: Treatment) -> None:
        """Stage a new treatment (with items) for persistence."""
        ...

    async def delete(self, treatment_id: int) -> None:
        """Remove a treatment and its items from persistence."""
        ...

    async def replace_items(
        self, treatment: Treatment, items: Sequence[DomainTreatmentItem]
    ) -> None:
        """Stage a validated full replacement using adapter-owned item mapping."""
        ...

    async def list_by_cattle(
        self, cattle_id: int, *, offset: int = 0, limit: int = 200
    ) -> list[Treatment]:
        """Return a bounded reverse-chronological page."""
        ...

    async def count_by_cattle(self, cattle_id: int) -> int:
        """Return the total number of retained treatments for one cattle."""
        ...


@runtime_checkable
class LoginLimiter(Protocol):
    """In-memory login-attempt counter for abuse protection."""

    async def record_attempt(self, email: str) -> int:
        """Record one failed attempt and return the new count."""
        ...

    def is_limited(self, email: str) -> bool:
        """Return True when the email is currently rate-limited."""
        ...

    def reset(self, email: str) -> None:
        """Clear the attempt count for an email after successful authentication."""
        ...


@runtime_checkable
class AuditStore(Protocol):
    """Persistence port for material-command audit events."""

    async def append(self, event: AuditEvent) -> None:
        """Persist an audit event."""
        ...


@runtime_checkable
class IdempotencyStore(Protocol):
    """In-transaction idempotency record store."""

    async def get(
        self,
        user_id: int,
        operation: str,
        key: str,
    ) -> dict[str, Any] | None:
        """Return the stored response for a key, if any."""
        ...

    async def store(
        self,
        user_id: int,
        operation: str,
        key: str,
        request_hash: str,
        response: dict[str, Any],
    ) -> None:
        """Store a response bound to a key and request hash."""
        ...


@runtime_checkable
class UnitOfWork(Protocol):
    """Atomic command boundary."""

    async def commit(self) -> None:
        """Persist all staged changes atomically."""
        ...

    async def rollback(self) -> None:
        """Discard all staged changes."""
        ...

    def request_lock(self, resource_type: str, resource_id: int) -> None:
        """Record an intent to lock a resource in sorted order."""
        ...


__all__ = [
    "Repository",
    "Clock",
    "Identifier",
    "PasswordHasher",
    "TokenService",
    "AuditStore",
    "IdempotencyStore",
    "UnitOfWork",
    "User",
    "RefreshSession",
    "UserRepository",
    "RefreshSessionRepository",
    "LoginLimiter",
    "Breed",
    "Cattle",
    "CattleStatusEvent",
    "BreedRepository",
    "CattleRepository",
    "CattleStatusEventRepository",
    "Weighing",
    "WeighingRepository",
    "Medication",
    "TreatmentItem",
    "Treatment",
    "MedicationRepository",
    "TreatmentRepository",
]
