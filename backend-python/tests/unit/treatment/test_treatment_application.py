"""Unit tests for medication and treatment application use cases.

These tests exercise medication commands, treatment create/update/delete,
cattle history, audit prior-state capture, atomicity, and rollback through
in-memory repositories and a recording audit store. They also prove treatment
independence from weighings by asserting the fake weighing repository is never
touched by treatment handlers.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from bovis.application.context import CommandContext
from bovis.domain.cattle import (
    Breed,
    Cattle,
    CattleNotFoundError,
    CattleStatus,
    CattleStatusEvent,
    StaleVersionError,
)
from bovis.domain.errors import ValidationError
from bovis.domain.lifecycle import LifecycleDateConflictError
from bovis.domain.treatment import (
    Medication,
    MedicationNameConflictError,
    MedicationNotFoundError,
    Treatment,
    TreatmentItem,
    TreatmentNotFoundError,
)
from bovis.infrastructure.fakes import DeterministicIdentifier, FakeUnitOfWork, FixedClock
from bovis.infrastructure.fakes.audit import RecordingAuditStore
from bovis.infrastructure.fakes.cattle import (
    InMemoryBreedRepository,
    InMemoryCattleRepository,
    InMemoryCattleStatusEventRepository,
)
from bovis.infrastructure.fakes.treatment import (
    InMemoryMedicationRepository,
    InMemoryTreatmentRepository,
)
from bovis.infrastructure.fakes.weighing import InMemoryWeighingRepository


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(today=date(2026, 1, 15))


@pytest.fixture
def uow() -> FakeUnitOfWork:
    return FakeUnitOfWork()


@pytest.fixture
def audit() -> RecordingAuditStore:
    return RecordingAuditStore()


@pytest.fixture
def identifier() -> DeterministicIdentifier:
    return DeterministicIdentifier(start=800)


@pytest.fixture
def context() -> CommandContext:
    return CommandContext(actor_id=10, request_id="req-t")


@pytest.fixture
def cattle_repo(uow: FakeUnitOfWork) -> InMemoryCattleRepository:
    repo = InMemoryCattleRepository()
    uow.register_repository("cattle", repo)
    return repo


@pytest.fixture
def breed_repo(uow: FakeUnitOfWork) -> InMemoryBreedRepository:
    repo = InMemoryBreedRepository()
    uow.register_repository("breeds", repo)
    return repo


@pytest.fixture
def event_repo(uow: FakeUnitOfWork) -> InMemoryCattleStatusEventRepository:
    repo = InMemoryCattleStatusEventRepository()
    uow.register_repository("status_events", repo)
    return repo


@pytest.fixture
def weighing_repo(uow: FakeUnitOfWork) -> InMemoryWeighingRepository:
    repo = InMemoryWeighingRepository()
    uow.register_repository("weighings", repo)
    return repo


@pytest.fixture
def medication_repo(uow: FakeUnitOfWork) -> InMemoryMedicationRepository:
    repo = InMemoryMedicationRepository()
    uow.register_repository("medications", repo)
    return repo


@pytest.fixture
def treatment_repo(uow: FakeUnitOfWork) -> InMemoryTreatmentRepository:
    repo = InMemoryTreatmentRepository()
    uow.register_repository("treatments", repo)
    return repo


@pytest.fixture
async def on_farm_cattle(
    cattle_repo: InMemoryCattleRepository,
    event_repo: InMemoryCattleStatusEventRepository,
    breed_repo: InMemoryBreedRepository,
    clock: FixedClock,
) -> Cattle:
    breed = Breed(
        id=1,
        name="nelore",
        display_name="Nelore",
        created_at=clock.now(),
        updated_at=clock.now(),
    )
    await breed_repo.add(breed)
    breed_repo.commit()
    cattle = Cattle.register_directly(
        cattle_id=100,
        cattle_number="C001",
        breed_id=1,
        registration_date=date(2026, 1, 10),
        actor_id=10,
        event_id=300,
        created_at=clock.now(),
    )
    await cattle_repo.add(cattle)
    await event_repo.add(cattle.status_events[0])
    cattle_repo.commit()
    event_repo.commit()
    return cattle


@pytest.fixture
async def ivermectin(
    medication_repo: InMemoryMedicationRepository,
    clock: FixedClock,
) -> Medication:
    medication = Medication(
        id=5,
        name="ivermectin",
        display_name="Ivermectin",
        created_at=clock.now(),
        updated_at=clock.now(),
    )
    await medication_repo.add(medication)
    medication_repo.commit()
    return medication


def _items(
    treatment_id: int,
    medication_id: int = 5,
    item_id: int = 1,
    clock: FixedClock | None = None,
) -> list[TreatmentItem]:
    timestamp = clock.now() if clock else datetime(2026, 1, 12, 9, 0)
    return [
        TreatmentItem(
            id=item_id,
            treatment_id=treatment_id,
            medication_id=medication_id,
            dosage=Decimal("12.5"),
            unit="mL",
            created_at=timestamp,
            updated_at=timestamp,
        ),
    ]


@pytest.fixture
async def existing_treatment(
    treatment_repo: InMemoryTreatmentRepository,
    on_farm_cattle: Cattle,
    ivermectin: Medication,
    clock: FixedClock,
) -> Treatment:
    treatment = Treatment(
        id=700,
        cattle_id=on_farm_cattle.id,
        administration_date=date(2026, 1, 12),
        description="Quarterly parasite control",
        actor_id=10,
        created_at=clock.now(),
        updated_at=clock.now(),
        version=1,
        items=_items(700, clock=clock),
    )
    await treatment_repo.add(treatment)
    treatment_repo.commit()
    return treatment


class TestCreateMedication:
    """Medication creation normalizes names and enforces uniqueness."""

    async def test_create_medication(
        self,
        context: CommandContext,
        medication_repo: InMemoryMedicationRepository,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        from bovis.application.treatment import CreateMedication

        handler = CreateMedication(medication_repo, identifier, clock, audit)
        result = await handler(context, name="  Ivermectin   MAX ", display_name="Ivermectin Max")
        assert result.name == "ivermectin max"
        assert result.active is True
        await uow.commit()
        audit.commit()
        assert len(medication_repo.committed) == 1
        assert audit.committed[0].action == "MEDICATION_CREATE"

    async def test_duplicate_name_rejected(
        self,
        context: CommandContext,
        medication_repo: InMemoryMedicationRepository,
        ivermectin: Medication,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import CreateMedication

        handler = CreateMedication(medication_repo, identifier, clock, audit)
        with pytest.raises(MedicationNameConflictError):
            await handler(context, name="IVERMECTIN", display_name="Ivermectin")

    async def test_empty_name_rejected(
        self,
        context: CommandContext,
        medication_repo: InMemoryMedicationRepository,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import CreateMedication

        handler = CreateMedication(medication_repo, identifier, clock, audit)
        with pytest.raises(ValidationError):
            await handler(context, name="   ", display_name="Blank")


class TestUpdateMedication:
    """Medication catalog metadata is mutable and audited."""

    async def test_update_medication(
        self,
        context: CommandContext,
        medication_repo: InMemoryMedicationRepository,
        ivermectin: Medication,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        from bovis.application.treatment import UpdateMedication

        handler = UpdateMedication(medication_repo, clock, audit)
        result = await handler(
            context,
            medication_id=ivermectin.id,
            display_name="Ivermectin Max",
            notes="Injectable solution",
            active=False,
        )
        assert result.display_name == "Ivermectin Max"
        assert result.active is False
        assert result.version == 2
        await uow.commit()
        audit.commit()
        assert audit.committed[0].action == "MEDICATION_UPDATE"

    async def test_unknown_medication_rejected(
        self,
        context: CommandContext,
        medication_repo: InMemoryMedicationRepository,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import UpdateMedication

        handler = UpdateMedication(medication_repo, clock, audit)
        with pytest.raises(MedicationNotFoundError):
            await handler(context, medication_id=999, display_name="Missing")


class TestCreateTreatment:
    """Treatment creation validates cattle, dates, items, and medications."""

    async def test_create_treatment(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        ivermectin: Medication,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        from bovis.application.treatment import CreateTreatment

        handler = CreateTreatment(
            treatment_repo, medication_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        result = await handler(
            context,
            cattle_id=on_farm_cattle.id,
            administration_date=date(2026, 1, 13),
            description="Quarterly parasite control",
            veterinarian="Dr. Smith",
            withdrawal_date=date(2026, 1, 20),
            items=[
                {
                    "medication_id": ivermectin.id,
                    "dosage": Decimal("12.5"),
                    "unit": "mL",
                    "route": "subcutaneous",
                    "notes": None,
                },
            ],
        )
        assert result.cattle_id == on_farm_cattle.id
        assert len(result.items) == 1
        assert result.items[0].medication_id == ivermectin.id
        await uow.commit()
        audit.commit()
        assert len(treatment_repo.committed) == 1
        assert audit.committed[0].action == "TREATMENT_CREATE"

    async def test_treatment_without_items_rejected(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import CreateTreatment

        handler = CreateTreatment(
            treatment_repo, medication_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(ValidationError):
            await handler(
                context,
                cattle_id=on_farm_cattle.id,
                administration_date=date(2026, 1, 13),
                description="Empty treatment",
                items=[],
            )
        assert not treatment_repo.staged
        assert not audit.staged

    async def test_unknown_medication_reference_rejected(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        ivermectin: Medication,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import CreateTreatment

        handler = CreateTreatment(
            treatment_repo, medication_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(MedicationNotFoundError):
            await handler(
                context,
                cattle_id=on_farm_cattle.id,
                administration_date=date(2026, 1, 13),
                description="Unknown medication",
                items=[{"medication_id": 999, "dosage": Decimal("1"), "unit": "mL"}],
            )
        assert not treatment_repo.staged
        assert len(medication_repo.committed) == 1  # no implicit medication creation

    async def test_future_date_rejected(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        ivermectin: Medication,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import CreateTreatment

        handler = CreateTreatment(
            treatment_repo, medication_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(ValidationError):
            await handler(
                context,
                cattle_id=on_farm_cattle.id,
                administration_date=date(2026, 1, 16),
                description="Future treatment",
                items=[{"medication_id": ivermectin.id, "dosage": Decimal("1"), "unit": "mL"}],
            )

    async def test_date_outside_on_farm_period_rejected(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        ivermectin: Medication,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import CreateTreatment

        handler = CreateTreatment(
            treatment_repo, medication_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(LifecycleDateConflictError):
            await handler(
                context,
                cattle_id=on_farm_cattle.id,
                administration_date=date(2026, 1, 5),
                description="Before registration",
                items=[{"medication_id": ivermectin.id, "dosage": Decimal("1"), "unit": "mL"}],
            )

    async def test_backdated_treatment_valid_for_dead_cattle(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        ivermectin: Medication,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        death = CattleStatusEvent(
            id=301,
            cattle_id=on_farm_cattle.id,
            previous_status=CattleStatus.ON_FARM,
            new_status=CattleStatus.DEAD,
            effective_date=date(2026, 1, 14),
            actor_id=10,
            created_at=clock.now(),
        )
        on_farm_cattle.status = CattleStatus.DEAD
        on_farm_cattle.status_events.append(death)
        await event_repo.add(death)
        event_repo.commit()

        from bovis.application.treatment import CreateTreatment

        handler = CreateTreatment(
            treatment_repo, medication_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        result = await handler(
            context,
            cattle_id=on_farm_cattle.id,
            administration_date=date(2026, 1, 13),
            description="Backdated treatment",
            items=[{"medication_id": ivermectin.id, "dosage": Decimal("1"), "unit": "mL"}],
        )
        assert result.administration_date == date(2026, 1, 13)

    async def test_unknown_cattle_rejected(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        ivermectin: Medication,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import CreateTreatment

        handler = CreateTreatment(
            treatment_repo, medication_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(CattleNotFoundError):
            await handler(
                context,
                cattle_id=999,
                administration_date=date(2026, 1, 13),
                description="Missing cattle",
                items=[{"medication_id": ivermectin.id, "dosage": Decimal("1"), "unit": "mL"}],
            )


class TestUpdateTreatment:
    """Treatment correction uses optimistic versions and revalidates dates."""

    async def test_update_treatment(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_treatment: Treatment,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        from bovis.application.treatment import UpdateTreatment

        handler = UpdateTreatment(
            treatment_repo, medication_repo, event_repo, identifier, clock, audit
        )
        result = await handler(
            context,
            treatment_id=existing_treatment.id,
            version=1,
            description="Corrected description",
            veterinarian="Dr. Smith",
        )
        assert result.description == "Corrected description"
        assert result.version == 2
        await uow.commit()
        audit.commit()
        assert audit.committed[0].action == "TREATMENT_UPDATE"
        assert audit.committed[0].prior_state["description"] == "Quarterly parasite control"

    async def test_stale_version_rejected(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_treatment: Treatment,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import UpdateTreatment

        handler = UpdateTreatment(
            treatment_repo, medication_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(StaleVersionError):
            await handler(
                context,
                treatment_id=existing_treatment.id,
                version=0,
                description="Late correction",
            )

    async def test_date_change_revalidates_lifecycle(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_treatment: Treatment,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import UpdateTreatment

        handler = UpdateTreatment(
            treatment_repo, medication_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(LifecycleDateConflictError):
            await handler(
                context,
                treatment_id=existing_treatment.id,
                version=1,
                administration_date=date(2026, 1, 5),
            )
        assert existing_treatment.administration_date == date(2026, 1, 12)

    async def test_item_replacement_requires_existing_medications(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_treatment: Treatment,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import UpdateTreatment

        handler = UpdateTreatment(
            treatment_repo, medication_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(MedicationNotFoundError):
            await handler(
                context,
                treatment_id=existing_treatment.id,
                version=1,
                items=[{"medication_id": 999, "dosage": Decimal("2"), "unit": "mL"}],
            )
        assert existing_treatment.items[0].medication_id == 5

    async def test_missing_treatment_rejected(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import UpdateTreatment

        handler = UpdateTreatment(
            treatment_repo, medication_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(TreatmentNotFoundError):
            await handler(
                context,
                treatment_id=999,
                version=1,
                description="Missing treatment",
            )


class TestDeleteTreatment:
    """Physical deletion records prior state with a required reason."""

    async def test_delete_treatment(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        existing_treatment: Treatment,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        from bovis.application.treatment import DeleteTreatment

        handler = DeleteTreatment(treatment_repo, clock, audit)
        await handler(
            context,
            treatment_id=existing_treatment.id,
            reason="entered against the wrong animal",
        )
        assert existing_treatment.id in treatment_repo.staged_deletes
        await uow.commit()
        audit.commit()
        assert audit.committed[0].action == "TREATMENT_DELETE"
        assert audit.committed[0].prior_state["id"] == existing_treatment.id
        assert audit.committed[0].prior_state["items"][0]["medication_id"] == 5
        assert audit.committed[0].reason == "entered against the wrong animal"

    async def test_missing_reason_rejected(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        existing_treatment: Treatment,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import DeleteTreatment

        handler = DeleteTreatment(treatment_repo, clock, audit)
        with pytest.raises(ValidationError):
            await handler(context, treatment_id=existing_treatment.id, reason="   ")
        assert not treatment_repo.staged_deletes

    async def test_missing_treatment_rejected(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import DeleteTreatment

        handler = DeleteTreatment(treatment_repo, clock, audit)
        with pytest.raises(TreatmentNotFoundError):
            await handler(context, treatment_id=999, reason="cleanup")


class TestTreatmentHistory:
    """History is returned in deterministic reverse-chronological order."""

    async def test_history_reverse_chronological(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        ivermectin: Medication,
        existing_treatment: Treatment,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import CreateTreatment, GetTreatmentHistory

        creator = CreateTreatment(
            treatment_repo, medication_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        await creator(
            context,
            cattle_id=on_farm_cattle.id,
            administration_date=date(2026, 1, 14),
            description="Newer treatment",
            items=[{"medication_id": ivermectin.id, "dosage": Decimal("1"), "unit": "mL"}],
        )

        history = GetTreatmentHistory(treatment_repo, cattle_repo)
        result = await history(on_farm_cattle.id)
        assert result["total"] == 2
        assert result["items"][0]["administration_date"] == "2026-01-14"
        assert result["items"][1]["administration_date"] == "2026-01-12"
        assert result["items"][0]["items"][0]["medication_id"] == ivermectin.id

    async def test_history_unknown_cattle_rejected(
        self,
        treatment_repo: InMemoryTreatmentRepository,
        cattle_repo: InMemoryCattleRepository,
    ) -> None:
        from bovis.application.treatment import GetTreatmentHistory

        history = GetTreatmentHistory(treatment_repo, cattle_repo)
        with pytest.raises(CattleNotFoundError):
            await history(999)


class TestTreatmentWeighingIndependence:
    """Treatment handlers never touch weighing storage."""

    async def test_treatment_commands_leave_weighing_storage_unchanged(
        self,
        context: CommandContext,
        treatment_repo: InMemoryTreatmentRepository,
        medication_repo: InMemoryMedicationRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        weighing_repo: InMemoryWeighingRepository,
        on_farm_cattle: Cattle,
        ivermectin: Medication,
        existing_treatment: Treatment,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.application.treatment import (
            CreateTreatment,
            DeleteTreatment,
            UpdateTreatment,
        )

        creator = CreateTreatment(
            treatment_repo, medication_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        updater = UpdateTreatment(
            treatment_repo, medication_repo, event_repo, identifier, clock, audit
        )
        deleter = DeleteTreatment(treatment_repo, clock, audit)

        await creator(
            context,
            cattle_id=on_farm_cattle.id,
            administration_date=date(2026, 1, 13),
            description="Independent treatment",
            items=[{"medication_id": ivermectin.id, "dosage": Decimal("1"), "unit": "mL"}],
        )
        await updater(
            context,
            treatment_id=existing_treatment.id,
            version=1,
            description="Corrected treatment",
        )
        await deleter(context, treatment_id=existing_treatment.id, reason="cleanup")

        assert not weighing_repo.staged
        assert not weighing_repo.committed
        assert not weighing_repo.staged_deletes

    def test_treatment_use_cases_have_no_weighing_or_transaction_dependency(self) -> None:
        import inspect

        from bovis.application import treatment as treatment_module

        for name in treatment_module.__all__:
            handler = getattr(treatment_module, name)
            if not callable(handler):
                continue
            signature = inspect.signature(handler.__init__)
            for parameter in signature.parameters:
                lowered = parameter.lower()
                assert "weighing" not in lowered
                assert "transaction" not in lowered
