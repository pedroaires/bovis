"""Unit tests for the cattle domain models.

These tests define breed and cattle invariants before the application use cases
and infrastructure adapters are implemented.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from bovis.application.snapshots import audit_snapshot
from bovis.domain.cattle import (
    Breed,
    Cattle,
    CattleOrigin,
    CattleStatus,
    CattleStatusEvent,
    InvalidLifecycleTransitionError,
    StaleVersionError,
    normalize_breed_name,
)
from bovis.domain.errors import ValidationError


class TestNormalizeBreedName:
    """Breed names are normalized for stable identity and uniqueness."""

    def test_lowercases_input(self) -> None:
        assert normalize_breed_name("Nelore") == "nelore"

    def test_strips_whitespace(self) -> None:
        assert normalize_breed_name("  Angus  ") == "angus"

    def test_collapses_internal_whitespace(self) -> None:
        assert normalize_breed_name("Brahman\tCross") == "brahman cross"

    def test_empty_name_rejected(self) -> None:
        with pytest.raises(ValidationError):
            normalize_breed_name("   ")


class TestBreed:
    """Breed catalog entries enforce required fields and versions."""

    def _valid_breed(self, **overrides: object) -> Breed:
        defaults = {
            "id": 1,
            "name": "nelore",
            "display_name": "Nelore",
            "created_at": datetime(2026, 1, 15, 10, 0),
            "updated_at": datetime(2026, 1, 15, 10, 0),
        }
        defaults.update(overrides)
        return Breed(**defaults)

    def test_breed_requires_positive_id(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_breed(id=0)

    def test_breed_requires_name(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_breed(name="")

    def test_breed_requires_display_name(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_breed(display_name="   ")

    def test_breed_requires_positive_version(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_breed(version=0)

    def test_update_display_name(self) -> None:
        breed = self._valid_breed(version=1)
        breed.update(display_name="Nelore Updated")
        assert breed.display_name == "Nelore Updated"
        assert breed.version == 2

    def test_update_empty_display_name_rejected(self) -> None:
        breed = self._valid_breed()
        with pytest.raises(ValidationError):
            breed.update(display_name="   ")


class TestCattleStatusEvent:
    """Status events capture lifecycle transitions."""

    def _valid_event(self, **overrides: object) -> CattleStatusEvent:
        defaults = {
            "id": 1,
            "cattle_id": 1,
            "new_status": CattleStatus.ON_FARM,
            "effective_date": date(2026, 1, 15),
            "actor_id": 10,
            "created_at": datetime(2026, 1, 15, 10, 0),
        }
        defaults.update(overrides)
        return CattleStatusEvent(**defaults)

    def test_event_requires_positive_id(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_event(id=0)

    def test_event_requires_positive_cattle_id(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_event(cattle_id=0)

    def test_event_requires_actor(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_event(actor_id=0)

    def test_event_rejects_empty_reason(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_event(reason="   ")

    def test_event_dict_contains_expected_fields(self) -> None:
        event = self._valid_event(
            previous_status=None,
            new_status=CattleStatus.ON_FARM,
            reason="direct registration",
        )
        data = audit_snapshot(event)
        assert data["new_status"] == "ON_FARM"
        assert data["previous_status"] is None
        assert data["reason"] == "direct registration"


class TestCattle:
    """Cattle records enforce identity, lifecycle, and archival invariants."""

    def _valid_cattle(self, **overrides: object) -> Cattle:
        defaults = {
            "id": 1,
            "cattle_number": "C001",
            "breed_id": 10,
            "origin": CattleOrigin.DIRECT_REGISTRATION,
            "registration_date": date(2026, 1, 15),
            "status": CattleStatus.ON_FARM,
            "created_at": datetime(2026, 1, 15, 10, 0),
            "updated_at": datetime(2026, 1, 15, 10, 0),
            "version": 1,
        }
        defaults.update(overrides)
        return Cattle(**defaults)

    def test_cattle_requires_positive_id(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_cattle(id=0)

    def test_cattle_requires_number(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_cattle(cattle_number="   ")

    def test_cattle_requires_breed_id(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_cattle(breed_id=0)

    def test_cattle_requires_status(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_cattle(status="")

    def test_direct_registration_factory_creates_on_farm_cattle(self) -> None:
        cattle, event = Cattle.register_directly(
            cattle_id=1,
            cattle_number="C001",
            breed_id=10,
            registration_date=date(2026, 1, 15),
            actor_id=100,
            event_id=50,
            created_at=datetime(2026, 1, 15, 10, 0),
        )
        assert cattle.status == CattleStatus.ON_FARM
        assert cattle.origin == CattleOrigin.DIRECT_REGISTRATION
        assert not hasattr(cattle, "status_events")
        assert event.new_status == CattleStatus.ON_FARM
        assert event.cattle_id == cattle.id
        assert event.created_at == cattle.created_at

    def test_operational_requires_on_farm_and_not_archived(self) -> None:
        operational = self._valid_cattle()
        archived = self._valid_cattle(archived_at=datetime(2026, 1, 16, 10, 0))
        sold = self._valid_cattle(status=CattleStatus.SOLD)
        assert operational.is_operational()
        assert not archived.is_operational()
        assert not sold.is_operational()

    def test_update_metadata_changes_allowed_fields(self) -> None:
        cattle = self._valid_cattle(version=1)
        cattle.update_metadata(version=1, notes="Updated notes", birth_date=date(2024, 3, 1))
        assert cattle.notes == "Updated notes"
        assert cattle.birth_date == date(2024, 3, 1)
        assert cattle.version == 2

    def test_update_metadata_rejects_stale_version(self) -> None:
        cattle = self._valid_cattle(version=2)
        with pytest.raises(StaleVersionError):
            cattle.update_metadata(version=1, notes="x")

    def test_update_metadata_preserves_status(self) -> None:
        cattle = self._valid_cattle(status=CattleStatus.ON_FARM, version=1)
        cattle.update_metadata(version=1, notes="x")
        assert cattle.status == CattleStatus.ON_FARM

    def test_mark_dead_requires_on_farm(self) -> None:
        cattle = self._valid_cattle(status=CattleStatus.SOLD)
        with pytest.raises(InvalidLifecycleTransitionError):
            cattle.mark_dead(
                effective_date=date(2026, 1, 20),
                reason="illness",
                actor_id=100,
                event_id=2,
            )

    def test_mark_dead_requires_reason(self) -> None:
        cattle = self._valid_cattle()
        with pytest.raises(ValidationError):
            cattle.mark_dead(
                effective_date=date(2026, 1, 20),
                reason="   ",
                actor_id=100,
                event_id=2,
            )

    def test_mark_dead_returns_event_and_changes_status(self) -> None:
        cattle = self._valid_cattle()
        event = cattle.mark_dead(
            effective_date=date(2026, 1, 20),
            reason="illness",
            actor_id=100,
            event_id=2,
        )
        assert cattle.status == CattleStatus.DEAD
        assert event.new_status == CattleStatus.DEAD
        assert event.previous_status == CattleStatus.ON_FARM
        assert cattle.version == 2
        assert event.created_at == cattle.updated_at == datetime(2026, 1, 15, 10, 0)
        assert not hasattr(cattle, "status_events")

    @pytest.mark.parametrize(
        ("method", "source", "target"),
        [
            ("sell", CattleStatus.ON_FARM, CattleStatus.SOLD),
            ("restore_after_sale", CattleStatus.SOLD, CattleStatus.ON_FARM),
            ("remove_after_purchase", CattleStatus.ON_FARM, CattleStatus.REMOVED),
        ],
    )
    def test_transaction_transition_updates_status_version_timestamp(
        self, method: str, source: CattleStatus, target: CattleStatus
    ) -> None:
        cattle = self._valid_cattle(status=source, version=4)
        updated_at = datetime(2026, 1, 20, 10, 0)
        getattr(cattle, method)(updated_at=updated_at)
        assert cattle.status == target
        assert cattle.version == 5
        assert cattle.updated_at == updated_at

    @pytest.mark.parametrize(
        ("method", "source"),
        [
            ("sell", CattleStatus.ON_FARM),
            ("restore_after_sale", CattleStatus.SOLD),
            ("remove_after_purchase", CattleStatus.ON_FARM),
        ],
    )
    def test_transaction_transition_rejects_other_statuses(
        self, method: str, source: CattleStatus
    ) -> None:
        for status in CattleStatus:
            if status == source:
                continue
            cattle = self._valid_cattle(status=status)
            before = audit_snapshot(cattle)
            with pytest.raises(InvalidLifecycleTransitionError):
                getattr(cattle, method)(updated_at=datetime(2026, 1, 20))
            assert audit_snapshot(cattle) == before

    def test_archive_sets_archived_at(self) -> None:
        cattle = self._valid_cattle()
        archived_at = datetime(2026, 1, 20, 10, 0)
        cattle.archive(archived_at=archived_at)
        assert cattle.archived_at == archived_at
        assert cattle.status == CattleStatus.ON_FARM

    def test_snapshot_excludes_internal_state(self) -> None:
        cattle = self._valid_cattle()
        public = audit_snapshot(cattle)
        assert public["cattle_id"] == 1
        assert public["status"] == "ON_FARM"
        assert "status_events" not in public


class TestCattleErrors:
    """Cattle domain errors carry stable English codes."""

    def test_breed_not_found_code(self) -> None:
        from bovis.domain.cattle import BreedNotFoundError

        assert BreedNotFoundError("missing").code == "BREED_NOT_FOUND"

    def test_cattle_number_conflict_code(self) -> None:
        from bovis.domain.cattle import CattleNumberConflictError

        assert CattleNumberConflictError("used").code == "CATTLE_NUMBER_CONFLICT"

    def test_stale_version_code(self) -> None:
        assert StaleVersionError("old").code == "STALE_VERSION"
