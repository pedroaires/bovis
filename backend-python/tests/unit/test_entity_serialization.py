"""Serialization belongs at application/API boundaries, not on domain entities."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from bovis.api.presenters import present, present_transaction_metadata
from bovis.application.snapshots import audit_snapshot
from bovis.domain.cattle import Breed, Cattle, CattleOrigin, CattleStatus, CattleStatusEvent
from bovis.domain.identity import RefreshSession, User
from bovis.domain.transaction import (
    PricingModel,
    Transaction,
    TransactionItem,
    TransactionOperation,
)
from bovis.domain.treatment import Medication, Treatment, TreatmentItem
from bovis.domain.weighing import Weighing

NOW = datetime(2026, 12, 8, 10, 30, tzinfo=UTC)
DAY = date(2026, 12, 1)
TIMES = {"created_at": NOW.isoformat(), "updated_at": NOW.isoformat()}

ITEM = TreatmentItem(1, 2, 3, Decimal("1.250"), "ml", NOW, NOW, "oral", "item notes")
ITEM_DATA = {
    "id": 1,
    "treatment_id": 2,
    "medication_id": 3,
    "dosage": Decimal("1.250"),
    "unit": "ml",
    "route": "oral",
    "notes": "item notes",
    **TIMES,
}
COMMERCIAL_ITEM = TransactionItem.create(
    cattle_id=1,
    cattle_number="A1",
    breed_name="Angus",
    weight=Decimal("210.25"),
    unit_price=Decimal("2.50"),
    pricing_model=PricingModel.BY_WEIGHT,
)
COMMERCIAL_ITEM_DATA = {
    "cattle_id": 1,
    "cattle_number": "A1",
    "breed_name": "Angus",
    "commercial_weight": "210.25",
    "unit_price": "2.50",
    "item_value": "525.63",
}
POSTED = Transaction.post(
    id=10,
    operation=TransactionOperation.SALE,
    pricing_model=PricingModel.BY_WEIGHT,
    transaction_date=DAY,
    items=(COMMERCIAL_ITEM,),
    adjustment=Decimal("-5"),
    counterparty="Farm",
    description=None,
    actor_id=4,
    created_at=NOW,
    updated_at=NOW,
)
POSTED_DATA = {
    "id": 10,
    "operation": "SALE",
    "pricing_model": "BY_WEIGHT",
    "transaction_date": DAY.isoformat(),
    "items": [COMMERCIAL_ITEM_DATA],
    "adjustment": "-5.00",
    "counterparty": "Farm",
    "description": None,
    "actor_id": 4,
    **TIMES,
    "subtotal": "525.63",
    "total": "520.63",
    "state": "POSTED",
    "version": 1,
    "reversal_of_id": None,
    "reversal_id": None,
    "reversal_reason": None,
}


@pytest.mark.parametrize("mapper", [audit_snapshot, present])
@pytest.mark.parametrize(
    ("entity", "expected"),
    [
        (
            Breed(1, "angus", "Angus", NOW, NOW),
            {"id": 1, "name": "angus", "display_name": "Angus", **TIMES, "version": 1},
        ),
        (
            Cattle(
                1,
                "A1",
                2,
                CattleOrigin.PURCHASE,
                DAY,
                CattleStatus.SOLD,
                NOW,
                NOW,
                3,
                birth_date=DAY,
                notes="notes",
                archived_at=NOW,
            ),
            {
                "cattle_id": 1,
                "cattle_number": "A1",
                "breed_id": 2,
                "origin": "PURCHASE",
                "registration_date": DAY.isoformat(),
                "birth_date": DAY.isoformat(),
                "status": "SOLD",
                "notes": "notes",
                "archived_at": NOW.isoformat(),
                **TIMES,
                "version": 3,
            },
        ),
        (
            CattleStatusEvent(
                1, 2, CattleStatus.SOLD, DAY, 4, NOW, CattleStatus.ON_FARM, "sale", 10
            ),
            {
                "id": 1,
                "cattle_id": 2,
                "previous_status": "ON_FARM",
                "new_status": "SOLD",
                "effective_date": DAY.isoformat(),
                "actor_id": 4,
                "reason": "sale",
                "related_transaction_id": 10,
                "created_at": NOW.isoformat(),
            },
        ),
        (
            User(1, "a@example.com", "a@example.com", "Alice", "secret-hash", NOW, NOW),
            {
                "id": 1,
                "email": "a@example.com",
                "display_name": "Alice",
                "is_admin": False,
                "active": True,
                "version": 1,
            },
        ),
        (
            Weighing(1, 2, Decimal("210.25"), DAY, 4, NOW, NOW, 1, "weight"),
            {
                "id": 1,
                "cattle_id": 2,
                "weight": Decimal("210.25"),
                "recorded_date": DAY.isoformat(),
                "description": "weight",
                "actor_id": 4,
                **TIMES,
                "version": 1,
            },
        ),
        (
            Medication(1, "vaccine", "Vaccine", NOW, NOW, notes="notes"),
            {
                "id": 1,
                "name": "vaccine",
                "display_name": "Vaccine",
                "active": True,
                "notes": "notes",
                **TIMES,
                "version": 1,
            },
        ),
        (ITEM, ITEM_DATA),
        (
            Treatment(2, 3, DAY, "Vaccination", 4, NOW, NOW, 1, "Vet", DAY, [ITEM]),
            {
                "id": 2,
                "cattle_id": 3,
                "administration_date": DAY.isoformat(),
                "description": "Vaccination",
                "veterinarian": "Vet",
                "withdrawal_date": DAY.isoformat(),
                "actor_id": 4,
                **TIMES,
                "version": 1,
                "items": [ITEM_DATA],
            },
        ),
        (COMMERCIAL_ITEM, COMMERCIAL_ITEM_DATA),
        (POSTED, POSTED_DATA),
    ],
)
def test_explicit_boundary_mapping_preserves_wire_fields(mapper, entity, expected):
    assert mapper(entity) == expected
    assert not hasattr(entity, "public_dict")
    assert not hasattr(entity, "to_dict")


def test_transaction_list_metadata_is_flattened_and_excludes_items():
    assert present_transaction_metadata(POSTED) == {
        key: value for key, value in POSTED_DATA.items() if key != "items"
    }


@pytest.mark.parametrize("mapper", [audit_snapshot, present])
def test_optional_fields_and_decimal_representation(mapper):
    cattle, event = Cattle.register_directly(
        cattle_id=1,
        cattle_number="A1",
        breed_id=2,
        registration_date=DAY,
        actor_id=4,
        event_id=1,
        created_at=NOW,
    )
    assert mapper(cattle)["birth_date"] is None
    assert mapper(cattle)["archived_at"] is None
    assert mapper(event)["previous_status"] is None
    item = TransactionItem.create(
        cattle_id=1,
        cattle_number="A1",
        breed_name="Angus",
        weight=None,
        unit_price=Decimal("100"),
        pricing_model=PricingModel.BY_HEAD,
    )
    assert mapper(item)["commercial_weight"] is None
    assert mapper(item)["unit_price"] == "100.00"
    assert isinstance(mapper(ITEM)["dosage"], Decimal)


@pytest.mark.parametrize("mapper", [audit_snapshot, present])
def test_unknown_objects_and_credentials_are_not_generically_serialized(mapper):
    session = RefreshSession(1, 2, "token-secret", "family", datetime(2027, 1, 1, tzinfo=UTC), NOW)
    with pytest.raises(TypeError):
        mapper(session)
    with pytest.raises(TypeError):
        mapper({"password_hash": "secret"})
