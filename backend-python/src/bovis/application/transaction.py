"""Commercial commands stage one atomic unit of work, never herd weighings."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any, cast

from bovis.application.cattle_numbers import check_duplicate_numbers
from bovis.application.context import CommandContext
from bovis.application.ports import (
    AuditStore,
    BreedRepository,
    CattleRepository,
    CattleStatusEventRepository,
    Clock,
    Identifier,
    UnitOfWork,
)
from bovis.application.transaction_ports import TransactionIdempotency, TransactionRepository
from bovis.domain.audit import AuditEvent
from bovis.domain.cattle import (
    BreedNotFoundError,
    Cattle,
    CattleNotFoundError,
    CattleOrigin,
    CattleStatus,
    CattleStatusEvent,
)
from bovis.domain.errors import ValidationError
from bovis.domain.lifecycle import LifecycleTimeline
from bovis.domain.pagination import Pagination
from bovis.domain.transaction import (
    PricingModel,
    Transaction,
    TransactionConflictError,
    TransactionItem,
    TransactionNotFoundError,
    TransactionOperation,
    TransactionState,
    validate_reversal,
)


class TransactionCommands:
    def __init__(
        self,
        *,
        transactions: TransactionRepository,
        breeds: BreedRepository,
        cattle: CattleRepository,
        events: CattleStatusEventRepository,
        audit: AuditStore,
        idempotency: TransactionIdempotency,
        identifier: Identifier,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self.transactions, self.breeds, self.cattle, self.events = (
            transactions,
            breeds,
            cattle,
            events,
        )
        self.audit, self.idempotency, self.identifier, self.clock, self.uow = (
            audit,
            idempotency,
            identifier,
            clock,
            uow,
        )

    async def _claim(
        self,
        context: CommandContext,
        operation: str,
        key: str,
        payload: dict[str, Any],
    ) -> tuple[str, dict[str, Any] | None]:
        if not key.strip() or len(key) > 255:
            raise ValidationError("idempotency key must contain 1 to 255 characters")
        digest = hashlib.sha256(
            json.dumps(payload, default=str, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return digest, await self.idempotency.claim(context.actor_id, operation, key, digest)

    async def _audit(
        self,
        context: CommandContext,
        action: str,
        entity_type: str,
        entity_id: int,
        prior: dict[str, Any],
        new: dict[str, Any],
        transaction_id: int,
        reason: str | None = None,
    ) -> None:
        await self.audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                request_id=context.request_id,
                timestamp=self.clock.now(),
                prior_state=prior,
                new_state=new,
                related_transaction_id=transaction_id,
                reason=reason,
            )
        )

    def _validate_date(self, target: date) -> None:
        if target > self.clock.current_date():
            raise ValidationError("transaction date cannot be in the future")

    async def purchase(
        self,
        context: CommandContext,
        *,
        idempotency_key: str,
        transaction_date: date,
        pricing_model: PricingModel,
        counterparty: str,
        description: str | None,
        adjustment: Decimal,
        items: list[dict[str, Any]],
        confirm_duplicate_numbers: bool = False,
    ) -> dict[str, Any]:
        payload = {
            "transaction_date": transaction_date,
            "pricing_model": pricing_model,
            "counterparty": counterparty,
            "description": description,
            "adjustment": adjustment,
            "items": items,
            "confirm_duplicate_numbers": confirm_duplicate_numbers,
        }
        digest, replay = await self._claim(context, "PURCHASE", idempotency_key, payload)
        if replay is not None:
            return cast(dict[str, Any], replay["body"])
        self._validate_date(transaction_date)
        numbers = [i["cattle_number"].strip() for i in items]
        if not numbers:
            raise ValidationError("purchase requires cattle items")
        duplicates = await check_duplicate_numbers(
            self.cattle,
            numbers,
            confirmed=confirm_duplicate_numbers,
        )
        now, transaction_id = self.clock.now(), self.identifier.next_id()
        cattle_records, snapshots, events = [], [], []
        for item, number in zip(items, numbers, strict=True):
            breed = await self.breeds.get(item["breed_id"])
            if breed is None:
                raise BreedNotFoundError("breed not found")
            birth_date = item.get("birth_date")
            if birth_date is not None and birth_date > transaction_date:
                raise ValidationError("birth date cannot follow purchase date")
            cattle = Cattle(
                id=self.identifier.next_id(),
                cattle_number=number,
                breed_id=breed.id,
                origin=CattleOrigin.PURCHASE,
                registration_date=transaction_date,
                status=CattleStatus.ON_FARM,
                created_at=now,
                updated_at=now,
                version=1,
                birth_date=birth_date,
                notes=item.get("notes"),
            )
            cattle_records.append(cattle)
            snapshots.append(
                TransactionItem.create(
                    cattle_id=cattle.id,
                    cattle_number=number,
                    breed_name=breed.display_name,
                    weight=item.get("commercial_weight"),
                    unit_price=item["unit_price"],
                    pricing_model=pricing_model,
                )
            )
            events.append(
                CattleStatusEvent(
                    id=self.identifier.next_id(),
                    cattle_id=cattle.id,
                    new_status=CattleStatus.ON_FARM,
                    effective_date=transaction_date,
                    actor_id=context.actor_id,
                    created_at=now,
                    reason="purchase",
                    related_transaction_id=transaction_id,
                )
            )
        transaction = Transaction.post(
            id=transaction_id,
            operation=TransactionOperation.PURCHASE,
            pricing_model=pricing_model,
            transaction_date=transaction_date,
            items=tuple(snapshots),
            adjustment=adjustment,
            counterparty=counterparty,
            description=description,
            actor_id=context.actor_id,
            created_at=now,
            updated_at=now,
        )
        await self.transactions.save(transaction)
        for cattle, event in zip(cattle_records, events, strict=True):
            await self.cattle.add(cattle)
            await self.events.add(event)
            await self._audit(
                context,
                "CATTLE_PURCHASE",
                "cattle",
                cattle.id,
                {},
                cattle.public_dict(),
                transaction_id,
            )
        response = transaction.public_dict()
        audit_state = {
            **response,
            **(
                {"duplicate_number_confirmation": {"confirmed": True, "duplicates": duplicates}}
                if duplicates
                else {}
            ),
        }
        await self._audit(
            context,
            "TRANSACTION_PURCHASE",
            "transaction",
            transaction_id,
            {},
            audit_state,
            transaction_id,
        )
        await self.idempotency.store(
            context.actor_id, "PURCHASE", idempotency_key, digest, {"status": 201, "body": response}
        )
        return response

    async def sale(
        self,
        context: CommandContext,
        *,
        idempotency_key: str,
        transaction_date: date,
        pricing_model: PricingModel,
        counterparty: str,
        description: str | None,
        adjustment: Decimal,
        items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        payload = {
            "transaction_date": transaction_date,
            "pricing_model": pricing_model,
            "counterparty": counterparty,
            "description": description,
            "adjustment": adjustment,
            "items": items,
        }
        digest, replay = await self._claim(context, "SALE", idempotency_key, payload)
        if replay is not None:
            return cast(dict[str, Any], replay["body"])
        self._validate_date(transaction_date)
        ids = [item["cattle_id"] for item in items]
        if not ids or len(set(ids)) != len(ids):
            raise ValidationError("sale requires distinct cattle")
        for cattle_id in sorted(ids):
            self.uow.request_lock("cattle", cattle_id)
        cattle_records = await self.transactions.lock_cattle(sorted(ids))
        if len(cattle_records) != len(ids):
            raise CattleNotFoundError("cattle not found")
        records = {c.id: c for c in cattle_records}
        blockers = await self.transactions.later_history(ids, transaction_date)
        if blockers:
            raise TransactionConflictError("sale date conflicts with later cattle history")
        snapshots = []
        for item in items:
            cattle = records[item["cattle_id"]]
            if not cattle.is_operational():
                raise TransactionConflictError("sale requires unarchived on-farm cattle")
            timeline = LifecycleTimeline.from_status_events(
                await self.events.list_by_cattle(cattle.id)
            )
            timeline.validate_transition_date(target=transaction_date)
            breed = await self.breeds.get(cattle.breed_id)
            if breed is None:
                raise BreedNotFoundError("breed not found")
            snapshots.append(
                TransactionItem.create(
                    cattle_id=cattle.id,
                    cattle_number=cattle.cattle_number,
                    breed_name=breed.display_name,
                    weight=item.get("commercial_weight"),
                    unit_price=item["unit_price"],
                    pricing_model=pricing_model,
                )
            )
        now = self.clock.now()
        transaction = Transaction.post(
            id=self.identifier.next_id(),
            operation=TransactionOperation.SALE,
            pricing_model=pricing_model,
            transaction_date=transaction_date,
            items=tuple(snapshots),
            adjustment=adjustment,
            counterparty=counterparty,
            description=description,
            actor_id=context.actor_id,
            created_at=now,
            updated_at=now,
        )
        await self.transactions.save(transaction)
        for cattle in cattle_records:
            prior = cattle.public_dict()
            await self.transactions.change_cattle_status(cattle.id, CattleStatus.SOLD, now)
            await self.events.add(
                CattleStatusEvent(
                    id=self.identifier.next_id(),
                    cattle_id=cattle.id,
                    previous_status=CattleStatus.ON_FARM,
                    new_status=CattleStatus.SOLD,
                    effective_date=transaction_date,
                    actor_id=context.actor_id,
                    created_at=now,
                    reason="sale",
                    related_transaction_id=transaction.id,
                )
            )
            changed = await self.cattle.get(cattle.id)
            assert changed is not None
            await self._audit(
                context,
                "CATTLE_SALE",
                "cattle",
                cattle.id,
                prior,
                changed.public_dict(),
                transaction.id,
            )
        response = transaction.public_dict()
        await self._audit(
            context, "TRANSACTION_SALE", "transaction", transaction.id, {}, response, transaction.id
        )
        await self.idempotency.store(
            context.actor_id, "SALE", idempotency_key, digest, {"status": 201, "body": response}
        )
        return response

    async def correct_metadata(
        self,
        context: CommandContext,
        *,
        transaction_id: int,
        version: int,
        counterparty: str | None,
        description: str | None,
        update_description: bool = True,
    ) -> dict[str, Any]:
        original = await self.transactions.get(transaction_id, for_update=True)
        if original is None:
            raise TransactionNotFoundError("transaction not found")
        corrected = original.correct_metadata(
            version=version,
            counterparty=counterparty,
            description=description if update_description else original.description,
            updated_at=self.clock.now(),
        )
        await self.transactions.save(corrected)
        await self._audit(
            context,
            "TRANSACTION_METADATA_UPDATE",
            "transaction",
            original.id,
            original.public_dict(),
            corrected.public_dict(),
            original.id,
        )
        return corrected.public_dict()

    async def reverse(
        self,
        context: CommandContext,
        *,
        transaction_id: int,
        idempotency_key: str,
        reason: str,
        confirm_duplicate_numbers: bool = False,
    ) -> dict[str, Any]:
        digest, replay = await self._claim(
            context,
            "REVERSAL",
            idempotency_key,
            {
                "transaction_id": transaction_id,
                "reason": reason,
                "confirm_duplicate_numbers": confirm_duplicate_numbers,
            },
        )
        if replay is not None:
            return cast(dict[str, Any], replay["body"])
        if not reason.strip():
            raise ValidationError("reversal reason is required")
        original = await self.transactions.get(transaction_id, for_update=True)
        if original is None:
            raise TransactionNotFoundError("transaction not found")
        validate_reversal(original, [])
        ids = [item.cattle_id for item in original.items]
        for cattle_id in sorted(ids):
            self.uow.request_lock("cattle", cattle_id)
        cattle_records = await self.transactions.lock_cattle(sorted(ids))
        if len(cattle_records) != len(ids):
            raise CattleNotFoundError("cattle not found")
        blockers = await self.transactions.later_history(
            ids, original.transaction_date, original.id
        )
        validate_reversal(original, blockers)
        is_sale = original.operation == TransactionOperation.SALE
        required_status = CattleStatus.SOLD if is_sale else CattleStatus.ON_FARM
        if any(c.status != required_status for c in cattle_records):
            raise TransactionConflictError("cattle status no longer matches original transaction")
        duplicates: list[dict[str, Any]] = []
        if is_sale:
            by_id = {c.id: c for c in cattle_records}
            operational_items = [
                (index, by_id[item.cattle_id])
                for index, item in enumerate(original.items)
                if by_id[item.cattle_id].archived_at is None
            ]
            # Compute details before raising so item indexes retain their original positions.
            duplicates = await check_duplicate_numbers(
                self.cattle,
                [c.cattle_number for _, c in operational_items],
                confirmed=True,
                exclude_ids=ids,
            )
            for detail in duplicates:
                detail["item_indexes"] = [operational_items[i][0] for i in detail["item_indexes"]]
            if duplicates and not confirm_duplicate_numbers:
                from bovis.domain.cattle_numbers import DuplicateNumberConfirmationRequiredError

                raise DuplicateNumberConfirmationRequiredError(duplicates)
        now, reversal_id = self.clock.now(), self.identifier.next_id()
        reversal = replace(
            original,
            id=reversal_id,
            state=TransactionState.POSTED,
            version=1,
            reversal_of_id=original.id,
            reversal_id=None,
            reversal_reason=reason.strip(),
            actor_id=context.actor_id,
            created_at=now,
            updated_at=now,
        )
        await self.transactions.save(reversal)
        await self.transactions.save(
            replace(
                original,
                state=TransactionState.REVERSED,
                reversal_id=reversal_id,
                version=original.version + 1,
                updated_at=now,
            )
        )
        target_status = CattleStatus.ON_FARM if is_sale else CattleStatus.REMOVED
        for cattle in cattle_records:
            prior = cattle.public_dict()
            await self.transactions.change_cattle_status(cattle.id, target_status, now)
            await self.events.add(
                CattleStatusEvent(
                    id=self.identifier.next_id(),
                    cattle_id=cattle.id,
                    previous_status=required_status,
                    new_status=target_status,
                    effective_date=original.transaction_date,
                    reason=reason.strip(),
                    actor_id=context.actor_id,
                    created_at=now,
                    related_transaction_id=reversal_id,
                )
            )
            changed = await self.cattle.get(cattle.id)
            assert changed is not None
            await self._audit(
                context,
                "CATTLE_TRANSACTION_REVERSE",
                "cattle",
                cattle.id,
                prior,
                changed.public_dict(),
                reversal_id,
                reason.strip(),
            )
        response = reversal.public_dict()
        evidence = {
            **response,
            **(
                {"duplicate_number_confirmation": {"confirmed": True, "duplicates": duplicates}}
                if duplicates
                else {}
            ),
        }
        await self._audit(
            context,
            "TRANSACTION_REVERSE",
            "transaction",
            original.id,
            original.public_dict(),
            evidence,
            reversal_id,
            reason.strip(),
        )
        await self.idempotency.store(
            context.actor_id,
            "REVERSAL",
            idempotency_key,
            digest,
            {"status": 201, "body": response},
        )
        return response


class TransactionQueries:
    def __init__(self, transactions: TransactionRepository, *, max_page_size: int = 100) -> None:
        self.transactions, self.max_page_size = transactions, max_page_size

    async def detail(self, transaction_id: int) -> dict[str, Any]:
        transaction = await self.transactions.get(transaction_id)
        if transaction is None:
            raise TransactionNotFoundError("transaction not found")
        return transaction.public_dict()

    async def list(
        self,
        *,
        page: int = 1,
        size: int = 20,
        operation: TransactionOperation | None = None,
        state: TransactionState | None = None,
    ) -> dict[str, Any]:
        pagination = Pagination(page, size, self.max_page_size)
        records, count = await self.transactions.list_page(
            offset=(pagination.page - 1) * pagination.size,
            limit=pagination.size,
            operation=operation,
            state=state,
        )
        return {"items": records, "total": count, "page": pagination.page, "size": pagination.size}
