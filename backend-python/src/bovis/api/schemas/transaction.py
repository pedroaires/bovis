"""English commercial transport models; calculated values are response-only."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Self

from pydantic import BaseModel, Field, model_validator

from bovis.domain.transaction import (
    PricingModel,
    TransactionConflictError,
    TransactionOperation,
    TransactionState,
)

from .cattle import CamelModel


class CommercialItemRequest(CamelModel):
    commercial_weight: Decimal | None = Field(None, gt=0, lt=100000000, allow_inf_nan=False)
    unit_price: Decimal = Field(gt=0, lt=10000000000, allow_inf_nan=False)


class PurchaseItemRequest(CommercialItemRequest):
    cattle_number: str = Field(min_length=1, max_length=64)
    breed_id: int = Field(gt=0)
    birth_date: date | None = None
    notes: str | None = None


class SaleItemRequest(CommercialItemRequest):
    cattle_id: int = Field(gt=0)


class TransactionPostRequest(CamelModel):
    transaction_date: date
    pricing_model: PricingModel
    counterparty: str = Field(min_length=1, max_length=255)
    description: str | None = None
    adjustment: Decimal = Field(Decimal(0), allow_inf_nan=False)


class PurchaseRequest(TransactionPostRequest):
    items: list[PurchaseItemRequest] = Field(min_length=1, max_length=1000)
    confirm_duplicate_numbers: bool = Field(
        False,
        alias="confirm_duplicate_numbers",
        description=(
            "Explicit acknowledgement after reviewing operational duplicate-number details."
        ),
    )


class SaleRequest(TransactionPostRequest):
    items: list[SaleItemRequest] = Field(min_length=1, max_length=1000)


class ReversalRequest(CamelModel):
    reason: str = Field(min_length=1)
    confirm_duplicate_numbers: bool = Field(False, alias="confirm_duplicate_numbers")


class TransactionMetadataRequest(CamelModel):
    version: int = Field(gt=0)
    counterparty: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_structure(cls, value: Any) -> Any:
        if isinstance(value, dict) and set(value) - {"version", "counterparty", "description"}:
            raise TransactionConflictError("only counterparty and description can be corrected")
        return value

    @model_validator(mode="after")
    def require_metadata(self) -> Self:
        if not self.model_fields_set.intersection({"counterparty", "description"}):
            raise TransactionConflictError(
                "metadata correction requires counterparty or description"
            )
        return self


class TransactionItemResponse(CamelModel):
    cattle_id: int
    cattle_number: str
    breed_name: str
    commercial_weight: Decimal | None
    unit_price: Decimal
    item_value: Decimal


class TransactionSummary(CamelModel):
    id: int
    operation: TransactionOperation
    pricing_model: PricingModel
    state: TransactionState
    transaction_date: date
    counterparty: str
    description: str | None
    subtotal: Decimal
    adjustment: Decimal
    total: Decimal
    actor_id: int
    created_at: datetime
    updated_at: datetime
    version: int
    reversal_of_id: int | None
    reversal_id: int | None = None
    reversal_reason: str | None


class TransactionResponse(TransactionSummary):
    items: list[TransactionItemResponse]


class TransactionPage(CamelModel):
    items: list[TransactionSummary]
    total: int
    page: int
    size: int


class DuplicateNumberDetail(BaseModel):
    cattle_number: str
    cattle_ids: list[int]
    item_indexes: list[int]


class HistoryBlocker(BaseModel):
    category: str
    id: int


class TransactionProblem(BaseModel):
    type: str
    title: str
    status: int
    code: str
    detail: str
    instance: str
    request_id: str = Field(alias="requestId")
    errors: list[DuplicateNumberDetail | HistoryBlocker | dict[str, Any]]
