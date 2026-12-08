"""Immutable posted commercial history, independent of herd measurements."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from bovis.domain.cattle import StaleVersionError
from bovis.domain.errors import DomainError, ValidationError
from bovis.domain.primitives import quantize_signed


class TransactionOperation(StrEnum):
    PURCHASE = "PURCHASE"
    SALE = "SALE"


class PricingModel(StrEnum):
    BY_WEIGHT = "BY_WEIGHT"
    BY_HEAD = "BY_HEAD"


class TransactionState(StrEnum):
    POSTED = "POSTED"
    REVERSED = "REVERSED"


class TransactionConflictError(DomainError):
    code = "TRANSACTION_CONFLICT"


class TransactionNotFoundError(DomainError):
    code = "TRANSACTION_NOT_FOUND"


class ReversalBlockedError(DomainError):
    code = "REVERSAL_BLOCKED"

    def __init__(self, blockers: list[dict[str, Any]]) -> None:
        super().__init__("later history blocks transaction reversal")
        self.errors = sorted(blockers, key=lambda record: (record["category"], record["id"]))


def positive_decimal(value: Decimal, field: str) -> Decimal:
    if not value.is_finite() or value <= 0:
        raise ValidationError(f"{field} must be positive and finite")
    result = quantize_signed(value)
    if result <= 0:
        raise ValidationError(f"{field} must remain positive after rounding")
    return result


@dataclass(frozen=True)
class TransactionItem:
    cattle_id: int
    cattle_number: str
    breed_name: str
    commercial_weight: Decimal | None
    unit_price: Decimal
    item_value: Decimal

    @property
    def weight(self) -> Decimal | None:
        return self.commercial_weight

    @classmethod
    def create(
        cls,
        *,
        cattle_id: int,
        cattle_number: str,
        breed_name: str,
        weight: Decimal | None,
        unit_price: Decimal,
        pricing_model: PricingModel,
    ) -> TransactionItem:
        if cattle_id < 1 or not cattle_number.strip() or not breed_name.strip():
            raise ValidationError("cattle identity and breed snapshots are required")
        price = positive_decimal(unit_price, "unit price")
        commercial_weight = (
            positive_decimal(weight, "commercial weight") if weight is not None else None
        )
        if pricing_model == PricingModel.BY_WEIGHT and commercial_weight is None:
            raise ValidationError("weight-priced items require commercial weight")
        value = price
        if pricing_model == PricingModel.BY_WEIGHT:
            assert commercial_weight is not None
            value = quantize_signed(commercial_weight * price)
        return cls(cattle_id, cattle_number, breed_name, commercial_weight, price, value)

    def public_dict(self) -> dict[str, Any]:
        return {
            "cattle_id": self.cattle_id,
            "cattle_number": self.cattle_number,
            "breed_name": self.breed_name,
            "commercial_weight": str(self.commercial_weight)
            if self.commercial_weight is not None
            else None,
            "unit_price": str(self.unit_price),
            "item_value": str(self.item_value),
        }


@dataclass(frozen=True)
class Transaction:
    id: int
    operation: TransactionOperation
    pricing_model: PricingModel
    transaction_date: date
    items: tuple[TransactionItem, ...]
    adjustment: Decimal
    counterparty: str
    description: str | None
    actor_id: int
    created_at: datetime
    updated_at: datetime
    subtotal: Decimal
    total: Decimal
    state: TransactionState = TransactionState.POSTED
    version: int = 1
    reversal_of_id: int | None = None
    reversal_id: int | None = None
    reversal_reason: str | None = None

    @classmethod
    def post(
        cls,
        *,
        id: int,
        operation: TransactionOperation,
        pricing_model: PricingModel,
        transaction_date: date,
        items: tuple[TransactionItem, ...],
        adjustment: Decimal,
        counterparty: str,
        description: str | None,
        actor_id: int,
        created_at: datetime,
        updated_at: datetime,
    ) -> Transaction:
        if not items or len({item.cattle_id for item in items}) != len(items):
            raise ValidationError("transaction requires distinct cattle items")
        if id < 1 or actor_id < 1 or not counterparty.strip():
            raise ValidationError("transaction identity, actor and counterparty are required")
        if not adjustment.is_finite():
            raise ValidationError("adjustment must be finite")
        for item in items:
            expected = TransactionItem.create(
                cattle_id=item.cattle_id,
                cattle_number=item.cattle_number,
                breed_name=item.breed_name,
                weight=item.commercial_weight,
                unit_price=item.unit_price,
                pricing_model=pricing_model,
            )
            if expected != item:
                raise ValidationError("item values must match server calculations")
        subtotal = quantize_signed(sum((item.item_value for item in items), Decimal(0)))
        adjustment = quantize_signed(adjustment)
        total = quantize_signed(subtotal + adjustment)
        if total < 0:
            raise ValidationError("transaction total cannot be negative")
        return cls(
            id,
            operation,
            pricing_model,
            transaction_date,
            tuple(items),
            adjustment,
            counterparty.strip(),
            description,
            actor_id,
            created_at,
            updated_at,
            subtotal,
            total,
        )

    def correct_metadata(
        self,
        *,
        version: int,
        counterparty: str | None,
        description: str | None,
        updated_at: datetime,
    ) -> Transaction:
        if version != self.version:
            raise StaleVersionError("stale transaction version")
        if self.state != TransactionState.POSTED or self.reversal_of_id is not None:
            raise TransactionConflictError(
                "only original posted transaction metadata can be corrected"
            )
        if counterparty is not None and not counterparty.strip():
            raise ValidationError("counterparty cannot be empty")
        return replace(
            self,
            counterparty=counterparty.strip() if counterparty is not None else self.counterparty,
            description=description,
            version=self.version + 1,
            updated_at=updated_at,
        )

    def public_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["items"] = [item.public_dict() for item in self.items]
        for name in ("transaction_date", "created_at", "updated_at"):
            result[name] = result[name].isoformat()
        for name in ("subtotal", "adjustment", "total"):
            result[name] = str(result[name])
        return result


def validate_reversal(transaction: Transaction, blockers: list[dict[str, Any]]) -> None:
    if transaction.state != TransactionState.POSTED or transaction.reversal_of_id is not None:
        raise TransactionConflictError("transaction cannot be reversed again")
    if blockers:
        raise ReversalBlockedError(blockers)
