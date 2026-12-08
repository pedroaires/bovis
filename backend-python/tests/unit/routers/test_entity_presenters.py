"""Transport and audit representations stay outside business entities."""

from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from bovis.api.presenters import present
from bovis.api.routers.auth import me
from bovis.api.routers.cattle import register_cattle
from bovis.api.schemas.cattle import CattleRegisterRequest, CattleResponse
from bovis.api.schemas.identity import UserResponse
from bovis.api.schemas.treatment import TreatmentResponse
from bovis.application.context import CommandContext
from bovis.application.snapshots import audit_snapshot
from bovis.domain.cattle import Cattle, CattleOrigin, CattleStatus
from bovis.domain.identity import User
from bovis.domain.treatment import Treatment, TreatmentItem
from bovis.infrastructure.database import models

NOW = datetime(2026, 1, 1, 12)


def animal():
    return Cattle(
        id=42,
        cattle_number="A17",
        breed_id=1,
        origin=CattleOrigin.DIRECT_REGISTRATION,
        registration_date=NOW.date(),
        status=CattleStatus.ON_FARM,
        created_at=NOW,
        updated_at=NOW,
        version=1,
    )


def test_cattle_presenter_preserves_api_names_without_internal_history():
    cattle = animal()
    result = present(cattle)
    assert result["cattle_id"] == 42
    assert result["status"] == "ON_FARM"
    assert result["registration_date"] == "2026-01-01"
    assert "status_events" not in result
    wire = CattleResponse.model_validate(result).model_dump(mode="json", by_alias=True)
    assert wire["cattleId"] == 42
    assert wire["cattleNumber"] == "A17"
    assert wire["registrationDate"] == "2026-01-01"


async def test_registration_route_serializes_domain_entity_without_orm_methods():
    cattle = animal()
    handler = AsyncMock(return_value=cattle)
    context = CommandContext(actor_id=1, request_id="request-1")
    request = CattleRegisterRequest(cattle_number="A17", breed_id=1, registration_date=NOW.date())
    result = await register_cattle(request, context, handler)
    assert result == present(cattle)
    assert not hasattr(cattle, "public_dict")
    handler.assert_awaited_once_with(
        context,
        cattle_number="A17",
        breed_id=1,
        registration_date=NOW.date(),
        notes=None,
        birth_date=None,
        confirm_duplicate_numbers=False,
    )


def test_audit_snapshot_does_not_change_after_entity_mutation():
    cattle = animal()
    prior = audit_snapshot(cattle)
    cattle.update_metadata(version=1, notes="Changed")
    assert prior["version"] == 1
    assert prior["notes"] is None
    assert audit_snapshot(cattle)["version"] == 2
    assert audit_snapshot(cattle)["notes"] == "Changed"


def test_user_presenter_and_snapshot_never_expose_credentials():
    user = User(
        id=1,
        email="admin@example.com",
        normalized_email="admin@example.com",
        display_name="Admin",
        password_hash="private-password-hash",
        created_at=NOW,
        updated_at=NOW,
        is_admin=True,
    )
    expected = {"id", "email", "display_name", "is_admin", "active", "version"}
    assert set(present(user)) == expected
    assert set(audit_snapshot(user)) == expected
    assert UserResponse.model_validate(present(user)).id == 1
    assert "private-password-hash" not in str(present(user))


async def test_authenticated_user_route_uses_domain_user_presenter():
    user = User(
        id=1,
        email="admin@example.com",
        normalized_email="admin@example.com",
        display_name="Admin",
        password_hash="private-password-hash",
        created_at=NOW,
        updated_at=NOW,
    )
    assert await me(user) == present(user)


def test_nested_treatment_items_preserve_decimal_and_date_representations():
    item = TreatmentItem(
        id=4,
        treatment_id=3,
        medication_id=2,
        dosage=Decimal("1.125"),
        unit="ml",
        created_at=NOW,
        updated_at=NOW,
    )
    treatment = Treatment(
        id=3,
        cattle_id=42,
        administration_date=date(2026, 1, 1),
        description="Routine treatment",
        actor_id=1,
        created_at=NOW,
        updated_at=NOW,
        version=1,
        items=[item],
    )
    result = present(treatment)
    parsed = TreatmentResponse.model_validate(result)
    assert parsed.items[0].dosage == Decimal("1.125")
    assert parsed.administration_date == NOW.date()
    prior = audit_snapshot(treatment)
    treatment.items[0].notes = "Changed"
    assert prior["items"][0]["notes"] is None


@pytest.mark.parametrize(
    "model",
    [
        models.Cattle,
        models.Breed,
        models.CattleStatusEvent,
        models.Weighing,
        models.Medication,
        models.Treatment,
        models.TreatmentItem,
        models.User,
        models.RefreshSession,
    ],
)
def test_orm_models_do_not_implement_domain_behavior_or_serialization(model):
    methods = {
        name
        for name, member in vars(model).items()
        if not name.startswith("_") and callable(member)
    }
    assert methods == set()
