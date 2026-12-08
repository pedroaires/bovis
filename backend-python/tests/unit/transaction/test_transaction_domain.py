from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from bovis.domain.errors import DomainError
from bovis.domain.transaction import (
    PricingModel,
    Transaction,
    TransactionItem,
    TransactionOperation,
    TransactionState,
    validate_reversal,
)

NOW = datetime(2026, 12, 8, tzinfo=UTC)


def item(weight=None, price="100.00", pricing=PricingModel.BY_HEAD, cattle_id=1):
    return TransactionItem.create(
        cattle_id=cattle_id,
        cattle_number="A1",
        breed_name="Angus",
        weight=weight,
        unit_price=Decimal(price),
        pricing_model=pricing,
    )


def transaction(**changes):
    values = {
        "id": 10,
        "operation": TransactionOperation.PURCHASE,
        "pricing_model": PricingModel.BY_HEAD,
        "transaction_date": date(2026, 12, 1),
        "items": (item(),),
        "adjustment": Decimal("-5"),
        "counterparty": "Farm",
        "description": None,
        "actor_id": 1,
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(changes)
    return Transaction.post(**values)


def test_states_snapshots_and_server_totals():
    assert set(TransactionState) == {"POSTED", "REVERSED"}
    assert set(TransactionOperation) == {"PURCHASE", "SALE"}
    head = item()
    assert head.weight is None and head.item_value == Decimal("100.00")
    assert item(weight=Decimal("200")).item_value == Decimal("100")
    weighted = item(Decimal("210.25"), "2.50", PricingModel.BY_WEIGHT)
    assert weighted.item_value == Decimal("525.63")
    posted = transaction(items=(weighted,), pricing_model=PricingModel.BY_WEIGHT)
    assert posted.subtotal == Decimal("525.63") and posted.total == Decimal("520.63")
    with pytest.raises(FrozenInstanceError):
        weighted.cattle_number = "changed"
    with pytest.raises(FrozenInstanceError):
        posted.total = Decimal("1")
    assert posted.items[0].breed_name == "Angus"


@pytest.mark.parametrize("weight", [None, Decimal("0"), Decimal("-1"), Decimal("NaN")])
def test_weight_pricing_requires_positive_finite_weight(weight):
    with pytest.raises(DomainError):
        item(weight, pricing=PricingModel.BY_WEIGHT)


@pytest.mark.parametrize("price", ["-1", "NaN", "Infinity"])
def test_invalid_price(price):
    with pytest.raises(DomainError):
        item(price=price)


def test_duplicate_cattle_empty_items_and_invalid_adjustment():
    for changes in (
        {"items": ()},
        {"items": (item(), item())},
        {"adjustment": Decimal("-101")},
        {"adjustment": Decimal("NaN")},
    ):
        with pytest.raises(DomainError):
            transaction(**changes)


def test_versioned_metadata_is_only_mutable_surface():
    original = transaction()
    corrected = original.correct_metadata(
        version=1,
        counterparty="Other farm",
        description="Correction",
        updated_at=NOW,
    )
    assert corrected.version == 2 and original.version == 1
    assert corrected.items == original.items and corrected.total == original.total
    assert corrected.transaction_date == original.transaction_date
    with pytest.raises(DomainError):
        corrected.correct_metadata(version=1, counterparty=None, description=None, updated_at=NOW)
    with pytest.raises(DomainError):
        replace(original, state=TransactionState.REVERSED).correct_metadata(
            version=1,
            counterparty=None,
            description=None,
            updated_at=NOW,
        )


@pytest.mark.parametrize("category", ["lifecycle", "transaction", "weighing", "treatment"])
def test_reversal_blockers_have_stable_categories_and_ids(category):
    with pytest.raises(DomainError) as error:
        validate_reversal(transaction(), [{"category": category, "id": 123}])
    assert error.value.code == "REVERSAL_BLOCKED"
    assert error.value.errors == [{"category": category, "id": 123}]


def test_safe_and_duplicate_reversal():
    validate_reversal(transaction(), [])
    with pytest.raises(DomainError):
        validate_reversal(replace(transaction(), state=TransactionState.REVERSED), [])


def test_documented_pricing_examples():
    weights = (Decimal("245.60"), Decimal("198.40"))
    weighted = tuple(
        item(weight, "4.50", PricingModel.BY_WEIGHT, cattle_id=index)
        for index, weight in enumerate(weights, 1)
    )
    purchase = transaction(
        items=weighted,
        pricing_model=PricingModel.BY_WEIGHT,
        adjustment=Decimal("12.50"),
    )
    assert [i.item_value for i in purchase.items] == [Decimal("1105.20"), Decimal("892.80")]
    assert purchase.subtotal == Decimal("1998.00") and purchase.total == Decimal("2010.50")
    heads = (item(Decimal("210"), "1500"), item(None, "1500", cattle_id=2))
    sale = transaction(items=heads, adjustment=Decimal("-25"))
    assert sale.subtotal == Decimal("3000.00") and sale.total == Decimal("2975.00")
