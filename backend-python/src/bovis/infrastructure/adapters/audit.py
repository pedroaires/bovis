"""SQLAlchemy-backed audit event persistence adapter."""

from __future__ import annotations

from pydantic_core import to_jsonable_python
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.ports import AuditStore
from bovis.domain.audit import AuditEvent
from bovis.infrastructure.database.models import AuditEvent as AuditEventORM


class SQLAlchemyAuditStore(AuditStore):
    """Persist domain audit events to the PostgreSQL audit_events table."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize with the shared async session."""
        self._session = session

    async def append(self, event: AuditEvent) -> None:
        """Append an audit event without committing the session."""
        orm_event = AuditEventORM(
            actor_id=event.actor_id,
            action=event.action,
            entity_type=event.entity_type,
            entity_id=event.entity_id,
            request_id=event.request_id,
            timestamp=event.timestamp,
            prior_state=to_jsonable_python(event.prior_state),
            new_state=to_jsonable_python(event.new_state),
            reason=event.reason,
            related_transaction_id=event.related_transaction_id,
        )
        self._session.add(orm_event)


__all__ = ["SQLAlchemyAuditStore"]
