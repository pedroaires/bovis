"""Persistence-only SQLAlchemy mappings for the existing PostgreSQL schema."""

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

from bovis.domain.cattle import CattleOrigin, CattleStatus
from bovis.domain.transaction import PricingModel, TransactionOperation, TransactionState


class Base(DeclarativeBase):
    """Shared declarative base."""


metadata = Base.metadata


class User(Base):
    """Stored account fields; account behavior belongs to the domain."""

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


class RefreshSession(Base):
    """Stored refresh-token session."""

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


class Breed(Base):
    """Stored breed catalog entry."""

    __tablename__ = "breeds"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Cattle(Base):
    """Stored cattle identity and current state."""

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
        order_by="[CattleStatusEvent.effective_date, CattleStatusEvent.id]",
    )
    weighings: Mapped[list[Weighing]] = relationship(
        back_populates="cattle", cascade="all, delete-orphan"
    )
    treatments: Mapped[list[Treatment]] = relationship(
        back_populates="cattle", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("ix_cattle_number", "cattle_number"),)


class CattleStatusEvent(Base):
    """Stored append-only lifecycle event."""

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


class Weighing(Base):
    """Stored independent weight measurement."""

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


class Medication(Base):
    """Stored medication catalog entry."""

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


class Treatment(Base):
    """Stored treatment aggregate."""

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


class TreatmentItem(Base):
    """Stored medication administration within a treatment."""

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


class Transaction(Base):
    """Stored commercial transaction and immutable snapshots."""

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
    """Stored immutable commercial snapshot."""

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
    """Stored idempotency result."""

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
    """Stored command audit evidence."""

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
