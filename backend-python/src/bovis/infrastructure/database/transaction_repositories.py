"""Commercial persistence with immutable snapshots and explicit row locks.

No repository commits. Compiled-SQL tests check intent, not real concurrency.
"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from bovis.application.ports import Cattle as CattleEntity
from bovis.domain.cattle import CattleStatus
from bovis.domain.transaction import (
    PricingModel,
    Transaction,
    TransactionConflictError,
    TransactionItem,
    TransactionOperation,
    TransactionState,
)
from bovis.infrastructure.database.models import (
    Cattle,
    CattleStatusEvent,
    Treatment,
    Weighing,
)
from bovis.infrastructure.database.models import Transaction as TransactionORM
from bovis.infrastructure.database.models import TransactionItem as TransactionItemORM


def cattle_lock_query(cattle_ids: Sequence[int]) -> Select[Cattle]:
    return (
        select(Cattle)
        .where(Cattle.id.in_(sorted(set(cattle_ids))))
        .order_by(Cattle.id)
        .with_for_update(of=Cattle)
        .execution_options(populate_existing=True)
    )


def transaction_detail_query(
    transaction_id: int, *, for_update: bool = False
) -> Select[TransactionORM]:
    query = (
        select(TransactionORM)
        .where(TransactionORM.id == transaction_id)
        .options(
            selectinload(TransactionORM.items),
        )
    )
    return query.with_for_update(of=TransactionORM) if for_update else query


def later_history_query(
    cattle_ids: Sequence[int], since: date, exclude_transaction_id: int | None = None
) -> Any:
    lifecycle = select(
        literal("lifecycle").label("category"), CattleStatusEvent.id.label("id")
    ).where(
        CattleStatusEvent.cattle_id.in_(cattle_ids),
        CattleStatusEvent.effective_date > since,
    )
    transaction = (
        select(literal("transaction").label("category"), TransactionORM.id.label("id"))
        .join(
            TransactionItemORM,
            TransactionItemORM.transaction_id == TransactionORM.id,
        )
        .where(
            TransactionItemORM.cattle_id.in_(cattle_ids), TransactionORM.transaction_date > since
        )
    )
    if exclude_transaction_id is not None:
        lifecycle = lifecycle.where(
            or_(
                CattleStatusEvent.related_transaction_id.is_(None),
                CattleStatusEvent.related_transaction_id != exclude_transaction_id,
            )
        )
        transaction = transaction.where(TransactionORM.id != exclude_transaction_id)
    records = union_all(
        lifecycle,
        transaction,
        select(literal("weighing").label("category"), Weighing.id.label("id")).where(
            Weighing.cattle_id.in_(cattle_ids),
            Weighing.recorded_date > since,
        ),
        select(literal("treatment").label("category"), Treatment.id.label("id")).where(
            Treatment.cattle_id.in_(cattle_ids),
            Treatment.administration_date > since,
        ),
    ).subquery()
    return (
        select(records.c.category, records.c.id)
        .distinct()
        .order_by(records.c.category, records.c.id)
    )


def transaction_list_query(
    *,
    offset: int,
    limit: int,
    operation: TransactionOperation | None = None,
    state: TransactionState | None = None,
) -> Any:
    reversal = aliased(TransactionORM)
    reversal_id = (
        select(reversal.id)
        .where(
            reversal.reversal_of_id == TransactionORM.id,
        )
        .correlate(TransactionORM)
        .scalar_subquery()
    )
    query = select(*TransactionORM.__table__.columns, reversal_id.label("reversal_id"))
    if operation is not None:
        query = query.where(TransactionORM.operation == operation)
    if state is not None:
        query = query.where(TransactionORM.state == state)
    return (
        query.order_by(TransactionORM.transaction_date.desc(), TransactionORM.id.desc())
        .offset(offset)
        .limit(limit)
    )


def to_domain(record: TransactionORM, reversal_id: int | None = None) -> Transaction:
    return Transaction(
        id=record.id,
        operation=TransactionOperation(record.operation),
        pricing_model=PricingModel(record.pricing_model),
        state=TransactionState(record.state),
        transaction_date=record.transaction_date,
        counterparty=record.counterparty,
        description=record.description,
        actor_id=record.actor_id,
        subtotal=record.subtotal,
        adjustment=record.adjustment or Decimal(0),
        total=record.total,
        created_at=record.created_at,
        updated_at=record.updated_at,
        version=record.version,
        reversal_of_id=record.reversal_of_id,
        reversal_id=reversal_id,
        reversal_reason=record.reversal_reason,
        items=tuple(
            TransactionItem(
                cattle_id=i.cattle_id,
                cattle_number=i.cattle_number,
                breed_name=i.breed_name,
                commercial_weight=i.commercial_weight,
                unit_price=i.unit_price,
                item_value=i.item_value,
            )
            for i in sorted(record.items, key=lambda i: i.position)
        ),
    )


class SQLAlchemyTransactionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, transaction_id: int, *, for_update: bool = False) -> Transaction | None:
        result = await self.session.execute(
            transaction_detail_query(transaction_id, for_update=for_update)
        )
        record = result.scalar_one_or_none()
        if record is None:
            return None
        reversal = await self.session.scalar(
            select(TransactionORM.id).where(TransactionORM.reversal_of_id == transaction_id),
        )
        return to_domain(record, reversal)

    async def save(self, transaction: Transaction) -> None:
        record = await self.session.get(TransactionORM, transaction.id)
        if record is None:
            self.session.add(
                TransactionORM(
                    id=transaction.id,
                    operation=transaction.operation,
                    pricing_model=transaction.pricing_model,
                    state=transaction.state,
                    transaction_date=transaction.transaction_date,
                    counterparty=transaction.counterparty,
                    description=transaction.description,
                    actor_id=transaction.actor_id,
                    subtotal=transaction.subtotal,
                    adjustment=transaction.adjustment,
                    total=transaction.total,
                    reversal_of_id=transaction.reversal_of_id,
                    reversal_reason=transaction.reversal_reason,
                    created_at=transaction.created_at,
                    updated_at=transaction.updated_at,
                    version=transaction.version,
                    items=[
                        TransactionItemORM(
                            position=index,
                            cattle_id=i.cattle_id,
                            cattle_number=i.cattle_number,
                            breed_name=i.breed_name,
                            commercial_weight=i.commercial_weight,
                            unit_price=i.unit_price,
                            item_value=i.item_value,
                        )
                        for index, i in enumerate(transaction.items)
                    ],
                )
            )
            return
        retained = to_domain(record)
        for field in (
            "operation",
            "pricing_model",
            "transaction_date",
            "items",
            "subtotal",
            "adjustment",
            "total",
            "actor_id",
            "created_at",
            "reversal_of_id",
            "reversal_reason",
        ):
            if getattr(retained, field) != getattr(transaction, field):
                raise TransactionConflictError("posted transaction structure is immutable")
        for field in ("counterparty", "description", "state", "updated_at", "version"):
            setattr(record, field, getattr(transaction, field))

    async def lock_cattle(self, cattle_ids: Sequence[int]) -> list[CattleEntity]:
        result = await self.session.execute(cattle_lock_query(cattle_ids))
        return list(result.scalars().all())

    async def change_cattle_status(
        self, cattle_id: int, status: CattleStatus, updated_at: datetime
    ) -> None:
        record = await self.session.get(Cattle, cattle_id)
        if record is None:
            raise TransactionConflictError("locked cattle no longer exists")
        record.status, record.updated_at = status, updated_at
        record.version += 1

    async def later_history(
        self, cattle_ids: Sequence[int], since: date, exclude_transaction_id: int | None = None
    ) -> list[dict[str, Any]]:
        result = await self.session.execute(
            later_history_query(cattle_ids, since, exclude_transaction_id)
        )
        return [dict(row) for row in result.mappings().all()]

    async def list_page(
        self,
        *,
        offset: int,
        limit: int,
        operation: TransactionOperation | None = None,
        state: TransactionState | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        query = transaction_list_query(offset=offset, limit=limit, operation=operation, state=state)
        result = await self.session.execute(query)
        count_query = select(func.count()).select_from(TransactionORM)
        if operation is not None:
            count_query = count_query.where(TransactionORM.operation == operation)
        if state is not None:
            count_query = count_query.where(TransactionORM.state == state)
        count = await self.session.scalar(count_query)
        return [dict(row) for row in result.mappings().all()], int(count or 0)
