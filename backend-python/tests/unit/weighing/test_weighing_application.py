"""Unit tests for weighing application use cases.

These tests exercise create/update/delete, atomic batch, grouped date
change/deletion, audit staging, and rollback behavior through in-memory
repositories and a recording audit store.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from bovis.application.context import CommandContext
from bovis.application.weighing import (
    ChangeWeighingGroupDate,
    CreateWeighing,
    CreateWeighingBatch,
    DeleteWeighing,
    DeleteWeighingGroup,
    UpdateWeighing,
)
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
from bovis.domain.weighing import (
    DuplicateDailyWeighingError,
    Weighing,
    WeighingBatchValidationError,
    WeighingNotFoundError,
)
from bovis.infrastructure.fakes import DeterministicIdentifier, FakeUnitOfWork, FixedClock
from bovis.infrastructure.fakes.audit import RecordingAuditStore
from bovis.infrastructure.fakes.cattle import (
    InMemoryBreedRepository,
    InMemoryCattleRepository,
    InMemoryCattleStatusEventRepository,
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
    return DeterministicIdentifier(start=500)


@pytest.fixture
def context() -> CommandContext:
    return CommandContext(actor_id=10, request_id="req-w")


@pytest.fixture
def weighing_repo(uow: FakeUnitOfWork) -> InMemoryWeighingRepository:
    repo = InMemoryWeighingRepository()
    uow.register_repository("weighings", repo)
    return repo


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
async def existing_weighing(
    weighing_repo: InMemoryWeighingRepository,
    on_farm_cattle: Cattle,
    clock: FixedClock,
) -> Weighing:
    weighing = Weighing(
        id=400,
        cattle_id=on_farm_cattle.id,
        weight=Decimal("320.00"),
        recorded_date=date(2026, 1, 12),
        actor_id=10,
        created_at=clock.now(),
        updated_at=clock.now(),
        version=1,
    )
    await weighing_repo.add(weighing)
    weighing_repo.commit()
    return weighing


def _make_weighing(
    weighing_id: int,
    cattle_id: int,
    recorded_date: date,
    clock: FixedClock,
    weight: Decimal = Decimal("310.00"),
) -> Weighing:
    return Weighing(
        id=weighing_id,
        cattle_id=cattle_id,
        weight=weight,
        recorded_date=recorded_date,
        actor_id=10,
        created_at=clock.now(),
        updated_at=clock.now(),
        version=1,
    )


@pytest.fixture
async def second_cattle(
    cattle_repo: InMemoryCattleRepository,
    event_repo: InMemoryCattleStatusEventRepository,
    breed_repo: InMemoryBreedRepository,
    clock: FixedClock,
) -> Cattle:
    cattle = Cattle.register_directly(
        cattle_id=101,
        cattle_number="C002",
        breed_id=1,
        registration_date=date(2026, 1, 10),
        actor_id=10,
        event_id=310,
        created_at=clock.now(),
    )
    await cattle_repo.add(cattle)
    await event_repo.add(cattle.status_events[0])
    cattle_repo.commit()
    event_repo.commit()
    return cattle


class TestCreateWeighing:
    """Weighing creation validates cattle, dates, and daily uniqueness."""

    async def test_create_weighing(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = CreateWeighing(weighing_repo, cattle_repo, event_repo, identifier, clock, audit)
        result = await handler(
            context,
            cattle_id=on_farm_cattle.id,
            weight=Decimal("325.50"),
            recorded_date=date(2026, 1, 13),
        )
        assert result.weight == Decimal("325.50")
        assert result.recorded_date == date(2026, 1, 13)
        await uow.commit()
        audit.commit()
        assert len(weighing_repo.committed) == 1
        assert audit.committed[0].action == "WEIGHING_CREATE"

    async def test_unknown_cattle_rejected(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = CreateWeighing(weighing_repo, cattle_repo, event_repo, identifier, clock, audit)
        with pytest.raises(CattleNotFoundError):
            await handler(
                context,
                cattle_id=999,
                weight=Decimal("300.00"),
                recorded_date=date(2026, 1, 13),
            )

    async def test_future_date_rejected(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = CreateWeighing(weighing_repo, cattle_repo, event_repo, identifier, clock, audit)
        with pytest.raises(ValidationError):
            await handler(
                context,
                cattle_id=on_farm_cattle.id,
                weight=Decimal("300.00"),
                recorded_date=date(2026, 1, 16),
            )

    async def test_date_outside_on_farm_period_rejected(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = CreateWeighing(weighing_repo, cattle_repo, event_repo, identifier, clock, audit)
        with pytest.raises(LifecycleDateConflictError):
            await handler(
                context,
                cattle_id=on_farm_cattle.id,
                weight=Decimal("300.00"),
                recorded_date=date(2026, 1, 5),
            )

    async def test_backdated_weighing_valid_for_dead_cattle(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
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

        handler = CreateWeighing(weighing_repo, cattle_repo, event_repo, identifier, clock, audit)
        result = await handler(
            context,
            cattle_id=on_farm_cattle.id,
            weight=Decimal("300.00"),
            recorded_date=date(2026, 1, 12),
        )
        assert result.recorded_date == date(2026, 1, 12)

    async def test_duplicate_daily_weighing_rejected(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        existing_weighing: Weighing,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = CreateWeighing(weighing_repo, cattle_repo, event_repo, identifier, clock, audit)
        with pytest.raises(DuplicateDailyWeighingError):
            await handler(
                context,
                cattle_id=on_farm_cattle.id,
                weight=Decimal("310.00"),
                recorded_date=existing_weighing.recorded_date,
            )


class TestUpdateWeighing:
    """Weighing correction uses optimistic versions and revalidates dates."""

    async def test_update_weight_and_description(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_weighing: Weighing,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = UpdateWeighing(weighing_repo, event_repo, clock, audit)
        result = await handler(
            context,
            weighing_id=existing_weighing.id,
            version=1,
            weight=Decimal("330.00"),
            description="Corrected",
        )
        assert result.weight == Decimal("330.00")
        assert result.version == 2
        await uow.commit()
        audit.commit()
        assert audit.committed[0].action == "WEIGHING_UPDATE"

    async def test_stale_version_rejected(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_weighing: Weighing,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = UpdateWeighing(weighing_repo, event_repo, clock, audit)
        with pytest.raises(StaleVersionError):
            await handler(
                context,
                weighing_id=existing_weighing.id,
                version=0,
                weight=Decimal("330.00"),
            )

    async def test_date_change_to_free_date(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_weighing: Weighing,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = UpdateWeighing(weighing_repo, event_repo, clock, audit)
        result = await handler(
            context,
            weighing_id=existing_weighing.id,
            version=1,
            recorded_date=date(2026, 1, 13),
        )
        assert result.recorded_date == date(2026, 1, 13)

    async def test_date_change_to_occupied_date_rejected(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        existing_weighing: Weighing,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        conflict = _make_weighing(401, on_farm_cattle.id, date(2026, 1, 13), clock)
        await weighing_repo.add(conflict)
        weighing_repo.commit()

        handler = UpdateWeighing(weighing_repo, event_repo, clock, audit)
        with pytest.raises(DuplicateDailyWeighingError):
            await handler(
                context,
                weighing_id=existing_weighing.id,
                version=1,
                recorded_date=date(2026, 1, 13),
            )

    async def test_missing_weighing_rejected(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = UpdateWeighing(weighing_repo, event_repo, clock, audit)
        with pytest.raises(WeighingNotFoundError):
            await handler(
                context,
                weighing_id=999,
                version=1,
                weight=Decimal("300.00"),
            )


class TestDeleteWeighing:
    """Physical deletion records the prior state in an audit event."""

    async def test_delete_weighing(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        existing_weighing: Weighing,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = DeleteWeighing(weighing_repo, clock, audit)
        await handler(context, weighing_id=existing_weighing.id)
        assert existing_weighing.id in weighing_repo.staged_deletes
        await uow.commit()
        audit.commit()
        assert audit.committed[0].action == "WEIGHING_DELETE"
        assert audit.committed[0].prior_state["id"] == existing_weighing.id

    async def test_missing_weighing_rejected(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = DeleteWeighing(weighing_repo, clock, audit)
        with pytest.raises(WeighingNotFoundError):
            await handler(context, weighing_id=999)


class TestCreateWeighingBatch:
    """Batches validate every item before staging any change."""

    async def test_batch_creates_all_items(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        second_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = CreateWeighingBatch(
            weighing_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        results = await handler(
            context,
            items=[
                {
                    "cattle_id": on_farm_cattle.id,
                    "weight": Decimal("320.00"),
                    "recorded_date": date(2026, 1, 11),
                },
                {
                    "cattle_id": second_cattle.id,
                    "weight": Decimal("325.00"),
                    "recorded_date": date(2026, 1, 12),
                },
            ],
        )
        assert len(results) == 2
        await uow.commit()
        audit.commit()
        assert len(weighing_repo.committed) == 2
        assert len(audit.committed) == 2

    async def test_one_invalid_item_persists_nothing(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        second_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = CreateWeighingBatch(
            weighing_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(WeighingBatchValidationError) as exc_info:
            await handler(
                context,
                items=[
                    {
                        "cattle_id": on_farm_cattle.id,
                        "weight": Decimal("320.00"),
                        "recorded_date": date(2026, 1, 11),
                    },
                    {
                        "cattle_id": second_cattle.id,
                        "weight": Decimal("0"),
                        "recorded_date": date(2026, 1, 12),
                    },
                ],
            )
        assert exc_info.value.errors[0].index == 1
        assert not weighing_repo.staged
        assert not audit.staged

    async def test_duplicate_cattle_within_batch_rejected(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = CreateWeighingBatch(
            weighing_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(WeighingBatchValidationError) as exc_info:
            await handler(
                context,
                items=[
                    {
                        "cattle_id": on_farm_cattle.id,
                        "weight": Decimal("320.00"),
                        "recorded_date": date(2026, 1, 11),
                    },
                    {
                        "cattle_id": on_farm_cattle.id,
                        "weight": Decimal("321.00"),
                        "recorded_date": date(2026, 1, 12),
                    },
                ],
            )
        assert exc_info.value.errors[0].index == 1


class TestChangeWeighingGroupDate:
    """Group date changes move every weighing on a date atomically."""

    async def test_group_date_change(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        existing_weighing: Weighing,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = ChangeWeighingGroupDate(weighing_repo, event_repo, clock, audit)
        results = await handler(
            context,
            group_date=date(2026, 1, 12),
            new_date=date(2026, 1, 13),
        )
        assert all(w.recorded_date == date(2026, 1, 13) for w in results)
        await uow.commit()
        audit.commit()

    async def test_group_date_change_future_rejected(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_weighing: Weighing,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = ChangeWeighingGroupDate(weighing_repo, event_repo, clock, audit)
        with pytest.raises(ValidationError):
            await handler(
                context,
                group_date=date(2026, 1, 12),
                new_date=date(2026, 1, 16),
            )

    async def test_group_date_change_conflict_changes_nothing(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        on_farm_cattle: Cattle,
        existing_weighing: Weighing,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        conflict = _make_weighing(402, on_farm_cattle.id, date(2026, 1, 13), clock)
        await weighing_repo.add(conflict)
        weighing_repo.commit()

        handler = ChangeWeighingGroupDate(weighing_repo, event_repo, clock, audit)
        with pytest.raises(DuplicateDailyWeighingError):
            await handler(
                context,
                group_date=date(2026, 1, 12),
                new_date=date(2026, 1, 13),
            )
        assert existing_weighing.recorded_date == date(2026, 1, 12)


class TestDeleteWeighingGroup:
    """Group deletion removes every weighing on a date with audit evidence."""

    async def test_group_deletion(
        self,
        context: CommandContext,
        weighing_repo: InMemoryWeighingRepository,
        on_farm_cattle: Cattle,
        existing_weighing: Weighing,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        other = _make_weighing(403, on_farm_cattle.id, date(2026, 1, 12), clock)
        await weighing_repo.add(other)
        weighing_repo.commit()

        handler = DeleteWeighingGroup(weighing_repo, clock, audit)
        await handler(context, group_date=date(2026, 1, 12))
        assert existing_weighing.id in weighing_repo.staged_deletes
        assert other.id in weighing_repo.staged_deletes
        await uow.commit()
        audit.commit()
        assert len(audit.committed) == 2


class TestTransactionIndependence:
    """Weighing handlers never depend on transaction posting."""

    def test_weighing_use_cases_have_no_transaction_dependency(self) -> None:
        import inspect

        from bovis.application import weighing as weighing_module

        for name in weighing_module.__all__:
            handler = getattr(weighing_module, name)
            if not callable(handler):
                continue
            signature = inspect.signature(handler.__init__)
            for parameter in signature.parameters:
                assert "transaction" not in parameter.lower()

    def test_weighing_domain_exposes_no_snapshot_factory(self) -> None:
        from bovis.domain import weighing as weighing_domain

        for name in vars(weighing_domain):
            assert "transaction" not in name.lower()
