"""SQLAlchemy ORM mappings for the Bovis PostgreSQL schema.

All table and column names use English identifiers. Domain concepts such as
cattle, breeds, treatments, and transactions are mapped independently from the
pure domain models so that the database layer can evolve without dragging
infrastructure imports into domain or application code.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from bovis.domain.cattle import (
    CattleOrigin,
    CattleStatus,
    InvalidLifecycleTransitionError,
    StaleVersionError,
)
from bovis.domain.errors import ValidationError
from bovis.domain.transaction import PricingModel, TransactionOperation, TransactionState
from bovis.domain.treatment import normalize_dosage
from bovis.domain.weighing import normalize_weight


class Base(DeclarativeBase):
    """Shared declarative base for all ORM mappings."""


metadata = Base.metadata


class User(Base):
    """Authenticated user account.

    This ORM model implements the same runtime interface as ``bovis.domain.identity.User``
    so that application use cases can operate on it directly while SQLAlchemy tracks
    pending changes for the unit of work.
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    normalized_email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}

    refresh_sessions: Mapped[list[RefreshSession]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    def disable(self) -> None:
        """Mark the account as inactive."""
        self.active = False
        self.version += 1

    def enable(self) -> None:
        """Mark the account as active."""
        self.active = True
        self.version += 1

    def update(
        self,
        *,
        display_name: str | None = None,
        is_admin: bool | None = None,
    ) -> None:
        """Update mutable account metadata."""
        if display_name is not None:
            self.display_name = display_name.strip()
        if is_admin is not None:
            self.is_admin = is_admin
        self.version += 1

    def can_login(self) -> bool:
        """Return True when the account is allowed to authenticate."""
        return self.active

    def public_dict(self) -> dict[str, object]:
        """Return public account fields as a dictionary."""
        return {
            "id": self.id,
            "email": self.email,
            "display_name": self.display_name,
            "is_admin": self.is_admin,
            "active": self.active,
            "version": self.version,
        }


class RefreshSession(Base):
    """Stored refresh-token session for rotating token lifecycle.

    This ORM model implements the same runtime interface as
    ``bovis.domain.identity.RefreshSession`` so application use cases can operate
    on it directly while SQLAlchemy tracks pending changes.
    """

    __tablename__ = "refresh_sessions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    family_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    user: Mapped[User] = relationship(back_populates="refresh_sessions")

    def revoke(self, *, rotated_at: datetime | None = None) -> None:
        """Mark this session as revoked."""
        self.revoked = True
        if rotated_at is not None:
            self.rotated_at = rotated_at

    def is_expired(self, now: datetime) -> bool:
        """Return True when the session has passed its expiry."""
        return now >= self.expires_at

    def is_usable(self, now: datetime) -> bool:
        """Return True when the session can be used for refresh or logout."""
        return not self.revoked and not self.is_expired(now)


class Breed(Base):
    """Explicit breed catalog entry.

    Implements the same runtime interface as ``bovis.domain.cattle.Breed`` so
    application use cases can operate on it directly.
    """

    __tablename__ = "breeds"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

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


class Cattle(Base):
    """One retained animal record with permanent identity.

    Implements the same runtime interface as ``bovis.domain.cattle.Cattle`` so
    application use cases can operate on it directly.
    """

    __tablename__ = "cattle"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cattle_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    breed_id: Mapped[int] = mapped_column(ForeignKey("breeds.id"), nullable=False)
    origin: Mapped[CattleOrigin] = mapped_column(String(32), nullable=False)
    registration_date: Mapped[date] = mapped_column(Date, nullable=False)
    birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[CattleStatus] = mapped_column(String(32), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}

    breed: Mapped[Breed] = relationship()
    status_events: Mapped[list[CattleStatusEvent]] = relationship(
        back_populates="cattle",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="[CattleStatusEvent.effective_date, CattleStatusEvent.id]",
    )
    weighings: Mapped[list[Weighing]] = relationship(
        back_populates="cattle", cascade="all, delete-orphan"
    )
    treatments: Mapped[list[Treatment]] = relationship(
        back_populates="cattle", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("ix_cattle_number", "cattle_number"),)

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
        """Update mutable cattle metadata with optimistic versioning."""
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
        """Mark cattle dead and append a status event."""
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
            "origin": self.origin.value if isinstance(self.origin, CattleOrigin) else self.origin,
            "registration_date": self.registration_date.isoformat(),
            "birth_date": self.birth_date.isoformat() if self.birth_date else None,
            "status": self.status.value if isinstance(self.status, CattleStatus) else self.status,
            "notes": self.notes,
            "archived_at": self.archived_at.isoformat() if self.archived_at else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "version": self.version,
        }


class CattleStatusEvent(Base):
    """Append-only lifecycle transition event for cattle.

    Implements the same runtime interface as
    ``bovis.domain.cattle.CattleStatusEvent`` so application use cases can
    operate on it directly.
    """

    __tablename__ = "cattle_status_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cattle_id: Mapped[int] = mapped_column(ForeignKey("cattle.id"), nullable=False, index=True)
    previous_status: Mapped[CattleStatus | None] = mapped_column(String(32), nullable=True)
    new_status: Mapped[CattleStatus] = mapped_column(String(32), nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    related_transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    cattle: Mapped[Cattle] = relationship(back_populates="status_events")
    related_transaction: Mapped[Transaction | None] = relationship()

    def to_dict(self) -> dict[str, object]:
        """Return the event as a plain dictionary."""
        previous = self.previous_status
        status = self.new_status
        return {
            "id": self.id,
            "cattle_id": self.cattle_id,
            "previous_status": previous.value if isinstance(previous, CattleStatus) else previous,
            "new_status": status.value if isinstance(status, CattleStatus) else status,
            "effective_date": self.effective_date.isoformat(),
            "reason": self.reason,
            "actor_id": self.actor_id,
            "related_transaction_id": self.related_transaction_id,
            "created_at": self.created_at.isoformat(),
        }


class Weighing(Base):
    """Independent cattle weight measurement.

    Implements the same runtime interface as ``bovis.domain.weighing.Weighing``
    so application use cases can operate on it directly.
    """

    __tablename__ = "weighings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cattle_id: Mapped[int] = mapped_column(ForeignKey("cattle.id"), nullable=False, index=True)
    weight: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    recorded_date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}

    cattle: Mapped[Cattle] = relationship(back_populates="weighings")

    __table_args__ = (UniqueConstraint("cattle_id", "recorded_date"),)

    def update(
        self,
        *,
        version: int,
        weight: Decimal | None = None,
        description: str | None = None,
    ) -> None:
        """Correct mutable weighing fields using an optimistic version."""
        if version != self.version:
            raise StaleVersionError("stale version")
        if weight is not None:
            self.weight = normalize_weight(weight)
        if description is not None:
            self.description = description if description.strip() else None
        self.version += 1

    def public_dict(self) -> dict[str, object]:
        """Return public weighing fields as a dictionary."""
        return {
            "id": self.id,
            "cattle_id": self.cattle_id,
            "weight": self.weight,
            "recorded_date": self.recorded_date.isoformat(),
            "description": self.description,
            "actor_id": self.actor_id,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "version": self.version,
        }


class Medication(Base):
    """Explicit medication catalog entry.

    Implements the same runtime interface as ``bovis.domain.treatment.Medication``
    so application use cases can operate on it directly.
    """

    __tablename__ = "medications"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}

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


class Treatment(Base):
    """Structured cattle treatment record.

    Implements the same runtime interface as ``bovis.domain.treatment.Treatment``
    so application use cases can operate on it directly.
    """

    __tablename__ = "treatments"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cattle_id: Mapped[int] = mapped_column(ForeignKey("cattle.id"), nullable=False, index=True)
    administration_date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    veterinarian: Mapped[str | None] = mapped_column(String(255), nullable=True)
    withdrawal_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    actor_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}

    cattle: Mapped[Cattle] = relationship(back_populates="treatments")
    items: Mapped[list[TreatmentItem]] = relationship(
        back_populates="treatment",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="TreatmentItem.id",
    )

    def update(
        self,
        *,
        version: int,
        description: str | None = None,
        veterinarian: str | None = None,
        withdrawal_date: date | None = None,
    ) -> None:
        """Correct mutable treatment fields using an optimistic version."""
        if version != self.version:
            raise StaleVersionError("stale version")
        if description is not None:
            if not description.strip():
                raise ValidationError("description cannot be empty")
            self.description = description.strip()
        if veterinarian is not None:
            self.veterinarian = veterinarian if veterinarian.strip() else None
        if withdrawal_date is not None:
            self.withdrawal_date = withdrawal_date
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


class TreatmentItem(Base):
    """One medication administration within a treatment.

    Implements the same runtime interface as
    ``bovis.domain.treatment.TreatmentItem`` so application use cases can
    operate on it directly.
    """

    __tablename__ = "treatment_items"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    treatment_id: Mapped[int] = mapped_column(
        ForeignKey("treatments.id"), nullable=False, index=True
    )
    medication_id: Mapped[int] = mapped_column(ForeignKey("medications.id"), nullable=False)
    dosage: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(64), nullable=False)
    route: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    treatment: Mapped[Treatment] = relationship(back_populates="items")
    medication: Mapped[Medication] = relationship()

    def validate(self) -> None:
        """Validate dosage, unit, and references using the shared domain rules."""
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


class Transaction(Base):
    """Atomic posted commercial transaction."""

    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    operation: Mapped[TransactionOperation] = mapped_column(String(32), nullable=False)
    pricing_model: Mapped[PricingModel] = mapped_column(String(32), nullable=False)
    state: Mapped[TransactionState] = mapped_column(
        String(32), nullable=False, default=TransactionState.POSTED
    )
    transaction_date: Mapped[date] = mapped_column(Date, nullable=False)
    counterparty: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reversal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    adjustment: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reversal_of_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id"), nullable=True, unique=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    items: Mapped[list[TransactionItem]] = relationship(
        back_populates="transaction",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="TransactionItem.position",
    )

    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}
    __table_args__ = (
        CheckConstraint("operation IN ('PURCHASE', 'SALE')", name="ck_transaction_operation"),
        CheckConstraint("pricing_model IN ('BY_WEIGHT', 'BY_HEAD')", name="ck_transaction_pricing"),
        CheckConstraint("state IN ('POSTED', 'REVERSED')", name="ck_transaction_state"),
        CheckConstraint("subtotal >= 0 AND total >= 0", name="ck_transaction_values"),
        CheckConstraint(
            "reversal_of_id IS NULL OR reversal_of_id <> id", name="ck_no_self_reversal"
        ),
        Index("ix_transaction_date_id", "transaction_date", "id"),
    )


class TransactionItem(Base):
    """Immutable commercial snapshot for one cattle record."""

    __tablename__ = "transaction_items"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id"), nullable=False, index=True
    )
    cattle_id: Mapped[int] = mapped_column(ForeignKey("cattle.id"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    cattle_number: Mapped[str] = mapped_column(String(64), nullable=False)
    breed_name: Mapped[str] = mapped_column(String(255), nullable=False)
    commercial_weight: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    item_value: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    transaction: Mapped[Transaction] = relationship(back_populates="items")
    cattle: Mapped[Cattle] = relationship()

    __table_args__ = (
        UniqueConstraint("transaction_id", "cattle_id"),
        UniqueConstraint("transaction_id", "position"),
        CheckConstraint(
            "commercial_weight IS NULL OR commercial_weight > 0", name="ck_commercial_weight"
        ),
        CheckConstraint("unit_price > 0 AND item_value >= 0", name="ck_transaction_item_values"),
    )


class IdempotencyRecord(Base):
    """Stored idempotency result scoped to user and operation."""

    __tablename__ = "idempotency_records"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    operation: Mapped[str] = mapped_column(String(64), nullable=False)
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (UniqueConstraint("user_id", "operation", "key"),)


class AuditEvent(Base):
    """Durable evidence of a committed material command."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    actor_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    request_id: Mapped[str] = mapped_column(String(255), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    prior_state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    new_state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    related_transaction_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


__all__ = [
    "Base",
    "metadata",
    "User",
    "RefreshSession",
    "Breed",
    "Cattle",
    "CattleOrigin",
    "CattleStatus",
    "CattleStatusEvent",
    "Weighing",
    "Medication",
    "Treatment",
    "TreatmentItem",
    "Transaction",
    "TransactionOperation",
    "PricingModel",
    "TransactionState",
    "TransactionItem",
    "IdempotencyRecord",
    "AuditEvent",
]
