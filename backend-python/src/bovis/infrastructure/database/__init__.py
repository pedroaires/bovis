"""SQLAlchemy persistence infrastructure."""

from __future__ import annotations

from bovis.infrastructure.database.models import (
    AuditEvent,
    Base,
    Breed,
    Cattle,
    CattleOrigin,
    CattleStatus,
    CattleStatusEvent,
    IdempotencyRecord,
    Medication,
    RefreshSession,
    Transaction,
    TransactionItem,
    TransactionOperation,
    TransactionState,
    Treatment,
    TreatmentItem,
    User,
    Weighing,
    metadata,
)
from bovis.infrastructure.database.repositories import SQLAlchemyRepository
from bovis.infrastructure.database.reset import ResetNotAllowedError, reset_database
from bovis.infrastructure.database.session import (
    create_async_engine_from_settings,
    create_session_factory,
)
from bovis.infrastructure.database.startup import (
    check_database_readiness,
    create_database_schema,
)
from bovis.infrastructure.database.unit_of_work import SQLAlchemyUnitOfWork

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
    "TransactionState",
    "TransactionItem",
    "IdempotencyRecord",
    "AuditEvent",
    "SQLAlchemyRepository",
    "SQLAlchemyUnitOfWork",
    "create_async_engine_from_settings",
    "create_session_factory",
    "create_database_schema",
    "check_database_readiness",
    "reset_database",
    "ResetNotAllowedError",
]
