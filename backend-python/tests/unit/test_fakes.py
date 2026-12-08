"""Self-tests for the in-memory fake test harness."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from bovis.domain.cattle import Cattle
from bovis.domain.identity import RefreshSession, User
from bovis.domain.treatment import Medication, Treatment, TreatmentItem
from bovis.domain.weighing import Weighing
from bovis.infrastructure.fakes import (
    DeterministicIdentifier,
    FakeIdempotencyStore,
    FakePasswordHasher,
    FakeTokenService,
    FakeUnitOfWork,
    FixedClock,
    InMemoryRepository,
)
from bovis.infrastructure.fakes.cattle import InMemoryCattleRepository
from bovis.infrastructure.fakes.idempotency import ConflictError
from bovis.infrastructure.fakes.identity import (
    InMemoryRefreshSessionRepository,
    InMemoryUserRepository,
)
from bovis.infrastructure.fakes.treatment import (
    InMemoryMedicationRepository,
    InMemoryTreatmentRepository,
)
from bovis.infrastructure.fakes.weighing import InMemoryWeighingRepository


@pytest.mark.parametrize(
    "kind", ["cattle", "weighing", "medication", "treatment", "user", "session"]
)
async def test_mutable_fake_aggregates_require_explicit_save(kind):
    now = datetime(2026, 1, 15)
    common = {"id": 1, "created_at": now, "updated_at": now}
    if kind == "cattle":
        entity, _ = Cattle.register_directly(
            cattle_id=1,
            cattle_number="A1",
            breed_id=1,
            registration_date=now.date(),
            actor_id=1,
            event_id=2,
            created_at=now,
        )
        repo, field, changed = InMemoryCattleRepository(), "notes", "changed"
    elif kind == "weighing":
        entity = Weighing(
            **common,
            cattle_id=1,
            recorded_date=now.date(),
            weight=Decimal("300"),
            actor_id=1,
            version=1,
        )
        repo, field, changed = InMemoryWeighingRepository(), "description", "changed"
    elif kind == "medication":
        entity = Medication(**common, name="medicine", display_name="Medicine")
        repo, field, changed = InMemoryMedicationRepository(), "notes", "changed"
    elif kind == "treatment":
        item = TreatmentItem(
            **common, treatment_id=1, medication_id=1, dosage=Decimal("1"), unit="mL"
        )
        entity = Treatment(
            **common,
            cattle_id=1,
            administration_date=now.date(),
            description="Original",
            actor_id=1,
            version=1,
            items=[item],
        )
        repo, field, changed = InMemoryTreatmentRepository(), "description", "changed"
    elif kind == "user":
        entity = User(
            **common,
            email="a@example.com",
            normalized_email="a@example.com",
            display_name="Original",
            password_hash="hashed",
            is_admin=False,
        )
        repo, field, changed = InMemoryUserRepository(), "display_name", "changed"
    else:
        entity = RefreshSession(
            id=1,
            user_id=1,
            token_hash="hash",
            family_id="family",
            created_at=now,
            expires_at=now + timedelta(days=1),
        )
        repo, field, changed = InMemoryRefreshSessionRepository(), "revoked", True
    original = getattr(entity, field)
    await repo.add(entity)
    repo.commit()
    loaded = await repo.get(1)
    setattr(loaded, field, changed)
    assert getattr(await repo.get(1), field) == original
    assert not repo.staged
    await repo.save(loaded)
    setattr(loaded, field, original)
    assert getattr(await repo.get(1), field) == changed
    assert getattr(repo.committed[1], field) == original
    repo.rollback()
    assert getattr(await repo.get(1), field) == original
    setattr(loaded, field, changed)
    await repo.save(loaded)
    repo.commit()
    assert getattr(await repo.get(1), field) == changed


async def test_cattle_fake_locks_sorted_unique_ids_and_returns_domain_entities():
    repo = InMemoryCattleRepository()
    now = datetime(2026, 1, 15)
    for cattle_id in (3, 1):
        cattle, _ = Cattle.register_directly(
            cattle_id=cattle_id,
            cattle_number=str(cattle_id),
            breed_id=1,
            registration_date=now.date(),
            actor_id=1,
            event_id=10 + cattle_id,
            created_at=now,
        )
        await repo.add(cattle)
    locked = await repo.lock_cattle([3, 1, 3, 2])
    assert repo.lock_requests == [1, 2, 3]
    assert [c.id for c in locked] == [1, 3]
    assert all(type(c) is Cattle for c in locked)
    locked[0].notes = "not saved"
    assert (await repo.get(1)).notes is None


class TestInMemoryRepository:
    """Repositories stage changes and commit or roll back atomically."""

    async def test_staged_entity_is_not_committed(self) -> None:
        repo: InMemoryRepository[str] = InMemoryRepository()
        await repo.add("entity")
        assert repo.staged
        assert not repo.committed

    async def test_commit_moves_staged_to_committed(self) -> None:
        repo: InMemoryRepository[str] = InMemoryRepository()
        await repo.add("entity")
        repo.commit()
        assert not repo.staged
        assert repo.committed

    async def test_rollback_discards_staged(self) -> None:
        repo: InMemoryRepository[str] = InMemoryRepository()
        await repo.add("entity")
        repo.rollback()
        assert not repo.staged
        assert not repo.committed

    async def test_get_returns_staged_or_committed(self) -> None:
        repo: InMemoryRepository[str] = InMemoryRepository()
        repo.stage(1, "committed")
        repo.commit()
        repo.stage(2, "staged")
        assert await repo.get(1) == "committed"
        assert await repo.get(2) == "staged"


class TestFakeUnitOfWork:
    """Unit of work tracks commit, rollback, and lock order."""

    async def test_commit_records_flag(self) -> None:
        uow = FakeUnitOfWork()
        await uow.commit()
        assert uow.committed
        assert not uow.rolled_back

    async def test_rollback_records_flag(self) -> None:
        uow = FakeUnitOfWork()
        await uow.rollback()
        assert uow.rolled_back
        assert not uow.committed

    async def test_lock_requests_recorded_in_order(self) -> None:
        uow = FakeUnitOfWork()
        uow.request_lock("cattle", 3)
        uow.request_lock("cattle", 1)
        uow.request_lock("cattle", 2)
        assert uow.lock_order == [
            ("cattle", 3),
            ("cattle", 1),
            ("cattle", 2),
        ]

    async def test_commit_propagates_to_registered_repositories(self) -> None:
        repo: InMemoryRepository[str] = InMemoryRepository()
        await repo.add("entity")
        uow = FakeUnitOfWork()
        uow.register_repository("items", repo)
        await uow.commit()
        assert repo.committed


class TestFixedClock:
    """Fixed clock returns deterministic time."""

    def test_current_date(self) -> None:
        clock = FixedClock(today=date(2026, 1, 15))
        assert clock.current_date() == date(2026, 1, 15)

    def test_now_defaults_to_start_of_day(self) -> None:
        clock = FixedClock(today=date(2026, 1, 15))
        assert clock.now() == datetime(2026, 1, 15, 0, 0)

    def test_now_uses_provided_datetime(self) -> None:
        dt = datetime(2026, 1, 15, 14, 30)
        clock = FixedClock(today=date(2026, 1, 15), current_datetime=dt)
        assert clock.now() == dt


class TestDeterministicIdentifier:
    """Identifiers are sequential and deterministic."""

    def test_sequential_identifiers(self) -> None:
        identifier = DeterministicIdentifier(start=10)
        assert identifier.next_id() == 10
        assert identifier.next_id() == 11
        assert identifier.next_id() == 12


class TestFakePasswordHasher:
    """Fake hasher verifies its own hashes deterministically."""

    def test_hash_includes_password(self) -> None:
        hasher = FakePasswordHasher()
        hashed = hasher.hash("password")
        assert hashed == "hashed:password"

    def test_verify_matches_hash(self) -> None:
        hasher = FakePasswordHasher()
        hashed = hasher.hash("password")
        assert hasher.verify("password", hashed)
        assert not hasher.verify("wrong", hashed)


class TestFakeTokenService:
    """Fake token service issues deterministic tokens."""

    def test_encode_and_decode_access_token(self) -> None:
        service = FakeTokenService(secret="abc")
        token = service.encode_access_token(user_id=5, is_admin=True)
        decoded = service.decode_access_token(token)
        assert decoded == {"user_id": 5, "is_admin": True}

    def test_decode_invalid_token_returns_none(self) -> None:
        service = FakeTokenService()
        assert service.decode_access_token("invalid") is None

    def test_refresh_token_counter(self) -> None:
        service = FakeTokenService()
        assert service.create_refresh_token() == "refresh-1"
        assert service.create_refresh_token() == "refresh-2"

    def test_refresh_token_hash_is_deterministic(self) -> None:
        service = FakeTokenService()
        assert service.hash_refresh_token("token") == "hash:token"


class TestFakeIdempotencyStore:
    """Idempotency store supports replay and payload-conflict detection."""

    async def test_store_and_get_response(self) -> None:
        store = FakeIdempotencyStore()
        await store.store(
            user_id=1,
            operation="purchase",
            key="key-1",
            request_hash="hash-1",
            response={"status": "created"},
        )
        response = await store.get(1, "purchase", "key-1")
        assert response == {"status": "created"}

    async def test_reuse_with_same_payload_succeeds(self) -> None:
        store = FakeIdempotencyStore()
        await store.store(1, "purchase", "key-1", "hash-1", {"status": "created"})
        await store.store(1, "purchase", "key-1", "hash-1", {"status": "created"})
        assert store.has_record(1, "purchase", "key-1")

    async def test_reuse_with_different_payload_raises(self) -> None:
        store = FakeIdempotencyStore()
        await store.store(1, "purchase", "key-1", "hash-1", {"status": "created"})
        with pytest.raises(ConflictError):
            await store.store(1, "purchase", "key-1", "hash-2", {"status": "created"})
