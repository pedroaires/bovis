"""Staged commercial persistence and idempotency for application unit tests."""

from collections.abc import Sequence
from copy import deepcopy
from datetime import date, datetime
from typing import Any, cast

from bovis.application.ports import (
    Cattle,
    CattleRepository,
    CattleStatusEventRepository,
    WeighingRepository,
)
from bovis.domain.cattle import CattleStatus
from bovis.domain.transaction import (
    Transaction,
    TransactionConflictError,
    TransactionOperation,
    TransactionState,
)
from bovis.infrastructure.fakes.repositories import InMemoryRepository


class TransactionIdempotencyStore:
    def __init__(self) -> None:
        self._committed: dict[tuple[int, str, str], dict[str, Any]] = {}
        self._staged: dict[tuple[int, str, str], dict[str, Any]] = {}

    async def claim(
        self, user_id: int, operation: str, key: str, request_hash: str
    ) -> dict[str, Any] | None:
        record = self._staged.get(
            (user_id, operation, key), self._committed.get((user_id, operation, key))
        )
        if record is None:
            return None
        if record["request_hash"] != request_hash:
            raise TransactionConflictError("idempotency key reused with different payload")
        return cast(dict[str, Any], deepcopy(record["response"]))

    async def get(self, user_id: int, operation: str, key: str) -> dict[str, Any] | None:
        record = self._staged.get(
            (user_id, operation, key), self._committed.get((user_id, operation, key))
        )
        return deepcopy(record["response"]) if record else None

    async def store(
        self, user_id: int, operation: str, key: str, request_hash: str, response: dict[str, Any]
    ) -> None:
        await self.claim(user_id, operation, key, request_hash)
        self._staged[(user_id, operation, key)] = {
            "request_hash": request_hash,
            "response": deepcopy(response),
        }

    def commit(self) -> None:
        self._committed.update(self._staged)
        self._staged.clear()

    def rollback(self) -> None:
        self._staged.clear()


class InMemoryTransactionRepository(InMemoryRepository[Transaction]):
    def __init__(
        self,
        cattle: CattleRepository,
        events: CattleStatusEventRepository,
        weighings: WeighingRepository,
    ) -> None:
        super().__init__()
        self.cattle, self.events, self.weighings = cattle, events, weighings
        self.history: list[dict[str, Any]] = []

    async def get(self, transaction_id: int, *, for_update: bool = False) -> Transaction | None:
        return await super().get(transaction_id)

    async def save(self, transaction: Transaction) -> None:
        self.stage(transaction.id, transaction)

    async def lock_cattle(self, cattle_ids: Sequence[int]) -> list[Cattle]:
        result = []
        for cattle_id in sorted(set(cattle_ids)):
            cattle = await self.cattle.get(cattle_id)
            if cattle is not None:
                result.append(cattle)
        return result

    async def change_cattle_status(
        self, cattle_id: int, status: CattleStatus, updated_at: datetime
    ) -> None:
        cattle = deepcopy(await self.cattle.get(cattle_id))
        assert cattle is not None
        cattle.status, cattle.updated_at = status, updated_at
        cattle.version += 1
        await self.cattle.add(cattle)

    async def later_history(
        self, cattle_ids: Sequence[int], since: date, exclude_transaction_id: int | None = None
    ) -> list[dict[str, Any]]:
        blockers = [
            {"category": r["category"], "id": r["id"]}
            for r in self.history
            if r["cattle_id"] in cattle_ids and r["date"] > since
        ]
        for cattle_id in cattle_ids:
            for event in await self.events.list_by_cattle(cattle_id):
                if event.effective_date > since and (
                    exclude_transaction_id is None
                    or event.related_transaction_id != exclude_transaction_id
                ):
                    blockers.append({"category": "lifecycle", "id": event.id})
            for weighing in await self.weighings.list_by_cattle(cattle_id):
                if weighing.recorded_date > since:
                    blockers.append({"category": "weighing", "id": weighing.id})
        for transaction in {**self._committed, **self._staged}.values():
            if (
                transaction.id != exclude_transaction_id
                and transaction.transaction_date > since
                and any(i.cattle_id in cattle_ids for i in transaction.items)
            ):
                blockers.append({"category": "transaction", "id": transaction.id})
        return sorted(blockers, key=lambda r: (r["category"], r["id"]))

    async def list_page(
        self,
        *,
        offset: int,
        limit: int,
        operation: TransactionOperation | None = None,
        state: TransactionState | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        records = sorted(
            (
                t
                for t in {**self._committed, **self._staged}.values()
                if (operation is None or t.operation == operation)
                and (state is None or t.state == state)
            ),
            key=lambda t: (t.transaction_date, t.id),
            reverse=True,
        )
        summaries = [
            {k: v for k, v in t.public_dict().items() if k != "items"}
            for t in records[offset : offset + limit]
        ]
        return summaries, len(records)
