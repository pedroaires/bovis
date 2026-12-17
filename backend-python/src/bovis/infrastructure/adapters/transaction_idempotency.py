"""Claim and complete commercial replay records inside the business transaction."""

from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.ports import Clock
from bovis.domain.transaction import TransactionConflictError
from bovis.infrastructure.database.models import IdempotencyRecord


def claim_query(
    user_id: int,
    operation: str,
    key: str,
    request_hash: str,
    clock: Clock,
    ttl_seconds: int,
) -> Any:
    now = clock.now()
    return (
        insert(IdempotencyRecord)
        .values(
            user_id=user_id,
            operation=operation,
            key=key,
            request_hash=request_hash,
            response_status=0,
            response_body={},
            created_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
        .on_conflict_do_nothing(
            index_elements=["user_id", "operation", "key"],
        )
        .returning(IdempotencyRecord.id)
    )


def record_query(user_id: int, operation: str, key: str, *, for_update: bool = False) -> Any:
    query = select(IdempotencyRecord).where(
        IdempotencyRecord.user_id == user_id,
        IdempotencyRecord.operation == operation,
        IdempotencyRecord.key == key,
    )
    return query.with_for_update() if for_update else query


class SQLAlchemyTransactionIdempotencyStore:
    def __init__(self, session: AsyncSession, clock: Clock, *, ttl_seconds: int = 86400) -> None:
        self.session, self.clock, self.ttl_seconds = session, clock, ttl_seconds

    async def claim(
        self, user_id: int, operation: str, key: str, request_hash: str
    ) -> dict[str, Any] | None:
        inserted = await self.session.execute(
            claim_query(user_id, operation, key, request_hash, self.clock, self.ttl_seconds),
        )
        if inserted.scalar_one_or_none() is not None:
            return None
        result = await self.session.execute(record_query(user_id, operation, key, for_update=True))
        record = result.scalar_one()
        now = self.clock.now()
        if record.expires_at <= now:
            record.request_hash, record.response_status, record.response_body = request_hash, 0, {}
            record.created_at, record.expires_at = now, now + timedelta(seconds=self.ttl_seconds)
            return None
        if record.request_hash != request_hash:
            raise TransactionConflictError("idempotency key reused with different payload")
        if record.response_status == 0:
            raise TransactionConflictError("idempotency command has no completed response")
        return {"status": record.response_status, "body": record.response_body}

    async def get(self, user_id: int, operation: str, key: str) -> dict[str, Any] | None:
        result = await self.session.execute(record_query(user_id, operation, key))
        record = result.scalar_one_or_none()
        if record is None or record.expires_at <= self.clock.now() or record.response_status == 0:
            return None
        return {"status": record.response_status, "body": record.response_body}

    async def store(
        self, user_id: int, operation: str, key: str, request_hash: str, response: dict[str, Any]
    ) -> None:
        result = await self.session.execute(record_query(user_id, operation, key, for_update=True))
        record = result.scalar_one()
        if record.request_hash != request_hash:
            raise TransactionConflictError("idempotency key reused with different payload")
        record.response_status, record.response_body = response["status"], response["body"]
