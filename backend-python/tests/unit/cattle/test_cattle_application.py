"""Unit tests for cattle registry application use cases.

These tests exercise breed and cattle commands through in-memory repositories,
a fake unit of work, and a recording audit store.
"""

from __future__ import annotations

from datetime import date

import pytest

from bovis.application.cattle import (
    ArchiveCattle,
    CreateBreed,
    DeleteBreed,
    GetBreed,
    GetCattleHistory,
    ListBreeds,
    MarkCattleDead,
    RegisterCattleDirectly,
    SearchCattle,
    UpdateCattleMetadata,
)
from bovis.application.context import CommandContext
from bovis.domain.cattle import (
    Breed,
    BreedInUseError,
    BreedNotFoundError,
    Cattle,
    CattleNumberConflictError,
    CattleOrigin,
    CattleStatus,
)
from bovis.domain.errors import ValidationError
from bovis.infrastructure.fakes import DeterministicIdentifier, FakeUnitOfWork, FixedClock
from bovis.infrastructure.fakes.audit import RecordingAuditStore
from bovis.infrastructure.fakes.cattle import (
    InMemoryBreedRepository,
    InMemoryCattleRepository,
    InMemoryCattleStatusEventRepository,
)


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
    return DeterministicIdentifier(start=1000)


@pytest.fixture
def breed_repo(uow: FakeUnitOfWork) -> InMemoryBreedRepository:
    repo = InMemoryBreedRepository()
    uow.register_repository("breeds", repo)
    return repo


@pytest.fixture
def cattle_repo(uow: FakeUnitOfWork) -> InMemoryCattleRepository:
    repo = InMemoryCattleRepository()
    uow.register_repository("cattle", repo)
    return repo


@pytest.fixture
def event_repo(uow: FakeUnitOfWork) -> InMemoryCattleStatusEventRepository:
    repo = InMemoryCattleStatusEventRepository()
    uow.register_repository("status_events", repo)
    return repo


@pytest.fixture
def context() -> CommandContext:
    return CommandContext(actor_id=10, request_id="req-1")


@pytest.fixture
async def existing_breed(breed_repo: InMemoryBreedRepository, clock: FixedClock) -> Breed:
    breed = Breed(
        id=1,
        name="nelore",
        display_name="Nelore",
        created_at=clock.now(),
        updated_at=clock.now(),
    )
    await breed_repo.add(breed)
    breed_repo.commit()
    return breed


@pytest.fixture
async def existing_cattle(
    existing_breed: Breed,
    cattle_repo: InMemoryCattleRepository,
    event_repo: InMemoryCattleStatusEventRepository,
    clock: FixedClock,
) -> Cattle:
    cattle = Cattle.register_directly(
        cattle_id=100,
        cattle_number="C001",
        breed_id=existing_breed.id,
        registration_date=date(2026, 1, 10),
        actor_id=10,
        event_id=200,
        created_at=clock.now(),
    )
    await cattle_repo.add(cattle)
    await event_repo.add(cattle.status_events[0])
    cattle_repo.commit()
    event_repo.commit()
    return cattle


class TestCreateBreed:
    """Breed creation enforces normalized unique names."""

    async def test_create_breed(
        self,
        context: CommandContext,
        breed_repo: InMemoryBreedRepository,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = CreateBreed(breed_repo, identifier, clock, audit)
        result = await handler(context, name="Angus", display_name="Angus Cattle")
        assert result.name == "angus"
        assert result.display_name == "Angus Cattle"
        await uow.commit()
        audit.commit()
        assert len(audit.committed) == 1
        assert audit.committed[0].action == "BREED_CREATE"

    async def test_duplicate_normalized_name_rejected(
        self,
        context: CommandContext,
        breed_repo: InMemoryBreedRepository,
        existing_breed: Breed,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = CreateBreed(breed_repo, identifier, clock, audit)
        with pytest.raises(CattleNumberConflictError):
            await handler(context, name="  NELore  ", display_name="Nelore 2")


class TestDeleteBreed:
    """Breed deletion preserves breeds referenced by cattle."""

    async def test_delete_unused_breed(
        self,
        context: CommandContext,
        breed_repo: InMemoryBreedRepository,
        existing_breed: Breed,
        cattle_repo: InMemoryCattleRepository,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = DeleteBreed(breed_repo, cattle_repo, clock, audit)
        await handler(context, breed_id=existing_breed.id)
        await uow.commit()
        audit.commit()
        assert await breed_repo.get(existing_breed.id) is None
        assert audit.committed[0].action == "BREED_DELETE"

    async def test_delete_referenced_breed_rejected(
        self,
        context: CommandContext,
        breed_repo: InMemoryBreedRepository,
        cattle_repo: InMemoryCattleRepository,
        existing_cattle: Cattle,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = DeleteBreed(breed_repo, cattle_repo, clock, audit)
        with pytest.raises(BreedInUseError):
            await handler(context, breed_id=existing_cattle.breed_id)

    async def test_delete_missing_breed_raises_not_found(
        self,
        context: CommandContext,
        breed_repo: InMemoryBreedRepository,
        cattle_repo: InMemoryCattleRepository,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = DeleteBreed(breed_repo, cattle_repo, clock, audit)
        with pytest.raises(BreedNotFoundError):
            await handler(context, breed_id=999)


class TestListAndGetBreeds:
    """Breed queries return public catalog data."""

    async def test_list_breeds(self, breed_repo: InMemoryBreedRepository, existing_breed: Breed):
        handler = ListBreeds(breed_repo)
        result = await handler()
        assert len(result) == 1
        assert result[0]["name"] == "nelore"

    async def test_get_breed(self, breed_repo: InMemoryBreedRepository, existing_breed: Breed):
        handler = GetBreed(breed_repo)
        result = await handler(existing_breed.id)
        assert result["id"] == existing_breed.id

    async def test_get_missing_breed_raises_not_found(self, breed_repo: InMemoryBreedRepository):
        handler = GetBreed(breed_repo)
        with pytest.raises(BreedNotFoundError):
            await handler(999)


class TestRegisterCattleDirectly:
    """Direct registration creates on-farm cattle with initial status event."""

    async def test_register_cattle_directly(
        self,
        context: CommandContext,
        breed_repo: InMemoryBreedRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_breed: Breed,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = RegisterCattleDirectly(
            breed_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        result = await handler(
            context,
            cattle_number="C002",
            breed_id=existing_breed.id,
            registration_date=date(2026, 1, 14),
        )
        assert result.cattle_number == "C002"
        assert result.status == CattleStatus.ON_FARM
        assert result.origin == CattleOrigin.DIRECT_REGISTRATION
        await uow.commit()
        audit.commit()
        assert len(cattle_repo.committed) == 1
        assert len(event_repo.committed) == 1
        assert audit.committed[0].action == "CATTLE_REGISTER"

    async def test_register_unknown_breed_rejected(
        self,
        context: CommandContext,
        breed_repo: InMemoryBreedRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = RegisterCattleDirectly(
            breed_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(BreedNotFoundError):
            await handler(
                context,
                cattle_number="C002",
                breed_id=999,
                registration_date=date(2026, 1, 14),
            )

    async def test_register_future_date_rejected(
        self,
        context: CommandContext,
        breed_repo: InMemoryBreedRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_breed: Breed,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = RegisterCattleDirectly(
            breed_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(ValidationError):
            await handler(
                context,
                cattle_number="C002",
                breed_id=existing_breed.id,
                registration_date=date(2026, 1, 16),
            )

    async def test_register_duplicate_operational_number_rejected(
        self,
        context: CommandContext,
        breed_repo: InMemoryBreedRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_breed: Breed,
        existing_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = RegisterCattleDirectly(
            breed_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(CattleNumberConflictError):
            await handler(
                context,
                cattle_number=existing_cattle.cattle_number,
                breed_id=existing_breed.id,
                registration_date=date(2026, 1, 14),
            )


class TestUpdateCattleMetadata:
    """Metadata updates respect optimistic versioning."""

    async def test_update_metadata(
        self,
        context: CommandContext,
        cattle_repo: InMemoryCattleRepository,
        existing_cattle: Cattle,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = UpdateCattleMetadata(cattle_repo, clock, audit)
        result = await handler(
            context,
            cattle_id=existing_cattle.id,
            version=1,
            notes="New notes",
        )
        assert result.notes == "New notes"
        assert result.version == 2
        await uow.commit()
        audit.commit()
        assert audit.committed[0].action == "CATTLE_UPDATE"

    async def test_stale_version_rejected(
        self,
        context: CommandContext,
        cattle_repo: InMemoryCattleRepository,
        existing_cattle: Cattle,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.domain.cattle import StaleVersionError

        handler = UpdateCattleMetadata(cattle_repo, clock, audit)
        with pytest.raises(StaleVersionError):
            await handler(context, cattle_id=existing_cattle.id, version=0, notes="x")


class TestMarkCattleDead:
    """Death registration transitions cattle and appends history."""

    async def test_mark_dead(
        self,
        context: CommandContext,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = MarkCattleDead(cattle_repo, event_repo, identifier, clock, audit)
        result = await handler(
            context,
            cattle_id=existing_cattle.id,
            effective_date=date(2026, 1, 14),
            reason="illness",
        )
        assert result.status == CattleStatus.DEAD
        await uow.commit()
        audit.commit()
        assert len(event_repo.committed) == 2
        assert audit.committed[0].action == "CATTLE_DEATH"

    async def test_future_death_date_rejected(
        self,
        context: CommandContext,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        handler = MarkCattleDead(cattle_repo, event_repo, identifier, clock, audit)
        with pytest.raises(ValidationError):
            await handler(
                context,
                cattle_id=existing_cattle.id,
                effective_date=date(2026, 1, 16),
                reason="illness",
            )

    async def test_backdated_death_conflicts_with_later_history(
        self,
        context: CommandContext,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
    ) -> None:
        from bovis.domain.cattle import CattleStatusEvent

        death_event = CattleStatusEvent(
            id=201,
            cattle_id=existing_cattle.id,
            previous_status=CattleStatus.ON_FARM,
            new_status=CattleStatus.DEAD,
            effective_date=date(2026, 1, 14),
            actor_id=10,
            created_at=clock.now(),
        )
        existing_cattle.status = CattleStatus.DEAD
        existing_cattle.status_events.append(death_event)
        await event_repo.add(death_event)
        event_repo.commit()

        handler = MarkCattleDead(cattle_repo, event_repo, identifier, clock, audit)
        from bovis.domain.lifecycle import LifecycleDateConflictError

        with pytest.raises(LifecycleDateConflictError):
            await handler(
                context,
                cattle_id=existing_cattle.id,
                effective_date=date(2026, 1, 12),
                reason="illness",
            )


class TestArchiveCattle:
    """Archival sets archived_at without changing lifecycle status."""

    async def test_archive(
        self,
        context: CommandContext,
        cattle_repo: InMemoryCattleRepository,
        existing_cattle: Cattle,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = ArchiveCattle(cattle_repo, clock, audit)
        result = await handler(context, cattle_id=existing_cattle.id)
        assert result.archived_at is not None
        assert result.status == CattleStatus.ON_FARM
        await uow.commit()
        audit.commit()
        assert audit.committed[0].action == "CATTLE_ARCHIVE"


class TestGetCattleHistory:
    """History returns status events in deterministic order."""

    async def test_history_includes_registration_event(
        self,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_cattle: Cattle,
    ) -> None:
        handler = GetCattleHistory(cattle_repo, event_repo)
        result = await handler(existing_cattle.id)
        assert len(result) == 1
        assert result[0]["new_status"] == "ON_FARM"


class TestSearchCattle:
    """Search filters return matching records."""

    async def test_search_by_number_returns_historical_records(
        self,
        cattle_repo: InMemoryCattleRepository,
        existing_cattle: Cattle,
    ) -> None:
        handler = SearchCattle(cattle_repo)
        result = await handler(cattle_number=existing_cattle.cattle_number)
        assert len(result) == 1
        assert result[0]["cattle_id"] == existing_cattle.id

    async def test_search_by_status(
        self,
        cattle_repo: InMemoryCattleRepository,
        existing_cattle: Cattle,
    ) -> None:
        handler = SearchCattle(cattle_repo)
        result = await handler(status="ON_FARM")
        assert len(result) == 1


class TestRollbackBehavior:
    """Failed commands leave repositories and audit uncommitted."""

    async def test_failed_registration_rolls_back(
        self,
        context: CommandContext,
        breed_repo: InMemoryBreedRepository,
        cattle_repo: InMemoryCattleRepository,
        event_repo: InMemoryCattleStatusEventRepository,
        existing_breed: Breed,
        existing_cattle: Cattle,
        identifier: DeterministicIdentifier,
        clock: FixedClock,
        audit: RecordingAuditStore,
        uow: FakeUnitOfWork,
    ) -> None:
        handler = RegisterCattleDirectly(
            breed_repo, cattle_repo, event_repo, identifier, clock, audit
        )
        with pytest.raises(CattleNumberConflictError):
            await handler(
                context,
                cattle_number=existing_cattle.cattle_number,
                breed_id=existing_breed.id,
                registration_date=date(2026, 1, 14),
            )
        await uow.rollback()
        audit.rollback()
        assert len(cattle_repo.committed) == 1
        assert len(event_repo.committed) == 1
        assert not audit.committed
        assert uow.rolled_back
