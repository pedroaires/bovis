"""Commercial persistence ports; no transport or persistence dependencies."""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any, Protocol

from bovis.application.ports import Cattle, IdempotencyStore
from bovis.domain.cattle import CattleStatus
from bovis.domain.transaction import Transaction, TransactionOperation, TransactionState


class TransactionRepository(Protocol):
    async def get(self, transaction_id: int, *, for_update: bool = False) -> Transaction | None: ...

    async def save(self, transaction: Transaction) -> None: ...

    async def lock_cattle(self, cattle_ids: Sequence[int]) -> list[Cattle]: ...

    async def change_cattle_status(
        self,
        cattle_id: int,
        status: CattleStatus,
        updated_at: datetime,
    ) -> None: ...

    async def later_history(
        self,
        cattle_ids: Sequence[int],
        since: date,
        exclude_transaction_id: int | None = None,
    ) -> list[dict[str, Any]]: ...

    async def list_page(
        self,
        *,
        offset: int,
        limit: int,
        operation: TransactionOperation | None = None,
        state: TransactionState | None = None,
    ) -> tuple[list[dict[str, Any]], int]: ...


class TransactionIdempotency(IdempotencyStore, Protocol):
    async def claim(
        self,
        user_id: int,
        operation: str,
        key: str,
        request_hash: str,
    ) -> dict[str, Any] | None:
        """Claim within the business transaction; return a matching completed response."""
        ...
