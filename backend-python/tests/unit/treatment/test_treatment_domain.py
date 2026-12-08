"""Unit tests for the treatment domain models and policies.

These tests define expected medication, treatment, and treatment-item
invariants, date rules, and weighing independence before the application
handlers are implemented.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from bovis.application.snapshots import audit_snapshot
from bovis.domain.cattle import CattleStatus, CattleStatusEvent, StaleVersionError
from bovis.domain.errors import ValidationError
from bovis.domain.lifecycle import LifecycleDateConflictError, LifecycleTimeline
from bovis.domain.treatment import (
    Medication,
    Treatment,
    TreatmentItem,
    normalize_dosage,
    normalize_medication_name,
    validate_administration_against_timeline,
    validate_administration_date,
)


def _item(**overrides: object) -> TreatmentItem:
    defaults: dict[str, object] = {
        "id": 1,
        "treatment_id": 10,
        "medication_id": 5,
        "dosage": Decimal("12.5"),
        "unit": "mL",
        "created_at": datetime(2026, 1, 12, 9, 0),
        "updated_at": datetime(2026, 1, 12, 9, 0),
    }
    defaults.update(overrides)
    return TreatmentItem(**defaults)  # type: ignore[arg-type]


def _treatment(**overrides: object) -> Treatment:
    defaults: dict[str, object] = {
        "id": 10,
        "cattle_id": 100,
        "administration_date": date(2026, 1, 12),
        "description": "Quarterly parasite control",
        "actor_id": 10,
        "created_at": datetime(2026, 1, 12, 9, 0),
        "updated_at": datetime(2026, 1, 12, 9, 0),
        "version": 1,
        "items": [_item()],
    }
    defaults.update(overrides)
    return Treatment(**defaults)  # type: ignore[arg-type]


class TestMedicationNameNormalization:
    """Medication names are normalized for stable uniqueness comparison."""

    def test_name_is_lowercased_stripped_and_collapsed(self) -> None:
        assert normalize_medication_name("  Ivermectin   MAX ") == "ivermectin max"

    def test_empty_name_rejected(self) -> None:
        with pytest.raises(ValidationError):
            normalize_medication_name("   ")


class TestMedication:
    """Medication catalog entries are explicit, active by default."""

    def _medication(self, **overrides: object) -> Medication:
        defaults: dict[str, object] = {
            "id": 5,
            "name": "ivermectin",
            "display_name": "Ivermectin",
            "created_at": datetime(2026, 1, 12, 9, 0),
            "updated_at": datetime(2026, 1, 12, 9, 0),
        }
        defaults.update(overrides)
        return Medication(**defaults)  # type: ignore[arg-type]

    def test_active_by_default(self) -> None:
        assert self._medication().active is True

    def test_blank_display_name_rejected(self) -> None:
        with pytest.raises(ValidationError):
            self._medication(display_name="   ")

    def test_positive_version_required(self) -> None:
        with pytest.raises(ValidationError):
            self._medication(version=0)

    def test_update_changes_metadata_and_advances_version(self) -> None:
        medication = self._medication()
        medication.update(display_name="Ivermectin Max", notes="Injectable", active=False)
        assert medication.display_name == "Ivermectin Max"
        assert medication.notes == "Injectable"
        assert medication.active is False
        assert medication.version == 2

    def test_update_blank_notes_become_none(self) -> None:
        medication = self._medication(notes="old")
        medication.update(notes="   ")
        assert medication.notes is None

    def test_public_dict_uses_snake_case_keys(self) -> None:
        data = audit_snapshot(self._medication())
        assert data["name"] == "ivermectin"
        assert data["display_name"] == "Ivermectin"
        assert data["active"] is True
        assert "version" in data


class TestTreatmentItemDosage:
    """Items reference existing medications with positive dosage and unit."""

    def test_positive_dosage_quantized_to_three_places(self) -> None:
        assert normalize_dosage(Decimal("12.5")) == Decimal("12.500")

    def test_zero_dosage_rejected(self) -> None:
        with pytest.raises(ValidationError):
            normalize_dosage(Decimal("0"))

    def test_negative_dosage_rejected(self) -> None:
        with pytest.raises(ValidationError):
            normalize_dosage(Decimal("-1.5"))

    def test_zero_dosage_rejected_on_item(self) -> None:
        with pytest.raises(ValidationError):
            _item(dosage=Decimal("0"))

    def test_medication_reference_required(self) -> None:
        with pytest.raises(ValidationError):
            _item(medication_id=0)

    def test_unit_required(self) -> None:
        with pytest.raises(ValidationError):
            _item(unit="   ")

    def test_public_dict_carries_item_details(self) -> None:
        data = audit_snapshot(_item())
        assert data["medication_id"] == 5
        assert data["dosage"] == Decimal("12.500")
        assert data["unit"] == "mL"


class TestTreatmentRequiredItems:
    """A treatment carries at least one medication item."""

    def test_empty_items_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _treatment(items=[])

    def test_blank_description_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _treatment(description="   ")

    def test_cattle_and_actor_required(self) -> None:
        with pytest.raises(ValidationError):
            _treatment(cattle_id=0)
        with pytest.raises(ValidationError):
            _treatment(actor_id=0)


class TestTreatmentCorrection:
    """Corrections use optimistic versions and validate replacements."""

    def test_update_fields_and_version(self) -> None:
        treatment = _treatment()
        treatment.update(
            version=1,
            description="Corrected description",
            veterinarian="Dr. Smith",
            withdrawal_date=date(2026, 1, 20),
        )
        assert treatment.description == "Corrected description"
        assert treatment.veterinarian == "Dr. Smith"
        assert treatment.withdrawal_date == date(2026, 1, 20)
        assert treatment.version == 2

    def test_stale_version_rejected(self) -> None:
        treatment = _treatment()
        with pytest.raises(StaleVersionError):
            treatment.update(version=0, description="Late correction")

    def test_update_with_empty_items_rejected(self) -> None:
        treatment = _treatment()
        with pytest.raises(ValidationError):
            treatment.update(version=1, items=[])

    def test_update_replaces_items(self) -> None:
        treatment = _treatment()
        replacement = _item(id=2, medication_id=6, dosage=Decimal("2"), unit="mL")
        treatment.update(version=1, items=[replacement])
        assert treatment.items == [replacement]
        assert treatment.version == 2

    def test_public_dict_includes_items_for_deletion_audit(self) -> None:
        data = audit_snapshot(_treatment())
        assert data["description"] == "Quarterly parasite control"
        assert isinstance(data["items"], list)
        assert data["items"][0]["medication_id"] == 5


class TestAdministrationDateRules:
    """Administration dates are non-future and lifecycle-valid."""

    def test_future_date_rejected(self) -> None:
        with pytest.raises(ValidationError):
            validate_administration_date(date(2026, 1, 16), current_date=date(2026, 1, 15))

    def test_past_date_accepted(self) -> None:
        validate_administration_date(date(2026, 1, 14), current_date=date(2026, 1, 15))

    def _history(self) -> list[CattleStatusEvent]:
        registration = CattleStatusEvent(
            id=300,
            cattle_id=100,
            previous_status=None,
            new_status=CattleStatus.ON_FARM,
            effective_date=date(2026, 1, 10),
            actor_id=10,
            created_at=datetime(2026, 1, 10, 9, 0),
        )
        death = CattleStatusEvent(
            id=301,
            cattle_id=100,
            previous_status=CattleStatus.ON_FARM,
            new_status=CattleStatus.DEAD,
            effective_date=date(2026, 1, 14),
            actor_id=10,
            created_at=datetime(2026, 1, 14, 9, 0),
        )
        return [registration, death]

    def test_date_inside_on_farm_period_accepted(self) -> None:
        timeline = LifecycleTimeline.from_status_events(self._history())
        validate_administration_against_timeline(timeline, date(2026, 1, 12))

    def test_date_outside_on_farm_period_rejected(self) -> None:
        timeline = LifecycleTimeline.from_status_events(self._history())
        with pytest.raises(LifecycleDateConflictError):
            validate_administration_against_timeline(timeline, date(2026, 1, 5))

    def test_backdated_treatment_valid_for_dead_cattle(self) -> None:
        timeline = LifecycleTimeline.from_status_events(self._history())
        validate_administration_against_timeline(timeline, date(2026, 1, 13))


class TestTreatmentWeighingIndependence:
    """The treatment domain never references weighing concepts."""

    def test_domain_module_has_no_weighing_names(self) -> None:
        from bovis.domain import treatment as treatment_domain

        for name in vars(treatment_domain):
            assert "weighing" not in name.lower()
