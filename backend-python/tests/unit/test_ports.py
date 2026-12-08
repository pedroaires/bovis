"""Verify application ports are valid protocols.

These minimal inline implementations confirm that mypy accepts fake and
production-style signatures against the protocol definitions.
"""

from datetime import date, datetime
from typing import Any

from bovis.application.ports import (
    Clock,
    IdempotencyStore,
    Identifier,
    PasswordHasher,
    Repository,
    TokenService,
    UnitOfWork,
)


class FakeRepository:
    async def get(self, entity_id: int) -> str | None:
        return None

    async def add(self, entity: str) -> None:
        return None

    async def list(self) -> list[str]:
        return []


class FakeClock:
    def current_date(self) -> date:
        return date.today()

    def now(self) -> datetime:
        return datetime.now()


class FakeIdentifier:
    def next_id(self) -> int:
        return 1


class FakePasswordHasher:
    def hash(self, password: str) -> str:
        return "hashed"

    def verify(self, password: str, hashed: str) -> bool:
        return True


class FakeTokenService:
    def encode_access_token(self, user_id: int, is_admin: bool) -> str:
        return "token"

    def decode_access_token(self, token: str) -> dict[str, Any] | None:
        return None

    def create_refresh_token(self) -> str:
        return "refresh"

    def hash_refresh_token(self, token: str) -> str:
        return "hashed"


class FakeIdempotencyStore:
    async def get(self, user_id: int, operation: str, key: str) -> dict[str, Any] | None:
        return None

    async def store(
        self,
        user_id: int,
        operation: str,
        key: str,
        request_hash: str,
        response: dict[str, Any],
    ) -> None:
        return None


class FakeUnitOfWork:
    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    def request_lock(self, resource_type: str, resource_id: int) -> None:
        return None


def test_fake_repository_is_a_repository() -> None:
    repo: Repository[str] = FakeRepository()
    assert isinstance(repo, Repository)


def test_fake_clock_is_a_clock() -> None:
    clock: Clock = FakeClock()
    assert isinstance(clock, Clock)


def test_fake_identifier_is_an_identifier() -> None:
    identifier: Identifier = FakeIdentifier()
    assert isinstance(identifier, Identifier)


def test_fake_password_hasher_is_a_password_hasher() -> None:
    hasher: PasswordHasher = FakePasswordHasher()
    assert isinstance(hasher, PasswordHasher)


def test_fake_token_service_is_a_token_service() -> None:
    service: TokenService = FakeTokenService()
    assert isinstance(service, TokenService)


def test_fake_idempotency_store_is_an_idempotency_store() -> None:
    store: IdempotencyStore = FakeIdempotencyStore()
    assert isinstance(store, IdempotencyStore)


def test_fake_unit_of_work_is_a_unit_of_work() -> None:
    uow: UnitOfWork = FakeUnitOfWork()
    assert isinstance(uow, UnitOfWork)
