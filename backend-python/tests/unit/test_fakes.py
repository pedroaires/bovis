"""Self-tests for the in-memory fake test harness."""

from datetime import date, datetime

import pytest

from bovis.infrastructure.fakes import (
    DeterministicIdentifier,
    FakeIdempotencyStore,
    FakePasswordHasher,
    FakeTokenService,
    FakeUnitOfWork,
    FixedClock,
    InMemoryRepository,
)
from bovis.infrastructure.fakes.idempotency import ConflictError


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
