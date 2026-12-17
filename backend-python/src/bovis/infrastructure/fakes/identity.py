"""In-memory identity repositories and login limiter for unit tests."""

from __future__ import annotations

from copy import deepcopy

from bovis.application.ports import (
    LoginLimiter,
    RefreshSession,
    RefreshSessionRepository,
    User,
    UserRepository,
)


class InMemoryUserRepository(UserRepository):
    """In-memory user repository with email indexing."""

    def __init__(self) -> None:
        """Initialize empty committed and staged storage."""
        self._committed: dict[int, User] = {}
        self._staged: dict[int, User] = {}

    async def get(self, user_id: int) -> User | None:
        """Return a staged or committed user by ID."""
        if user_id in self._staged:
            return deepcopy(self._staged[user_id])
        return deepcopy(self._committed.get(user_id))

    async def get_by_normalized_email(self, normalized_email: str) -> User | None:
        """Return a user by normalized email."""
        for user in {**self._committed, **self._staged}.values():
            if user.normalized_email == normalized_email:
                return deepcopy(user)
        return None

    async def add(self, user: User) -> None:
        """Stage a user for commit."""
        self._staged[user.id] = deepcopy(user)

    async def save(self, entity: User) -> None:
        """Stage an explicit aggregate update."""
        self._staged[entity.id] = deepcopy(entity)

    async def list(self) -> list[User]:
        """Return all committed and staged users."""
        return deepcopy(list({**self._committed, **self._staged}.values()))

    def commit(self) -> None:
        """Move staged users to committed storage."""
        self._committed.update(deepcopy(self._staged))
        self._staged.clear()

    def rollback(self) -> None:
        """Discard staged users."""
        self._staged.clear()

    @property
    def committed(self) -> dict[int, User]:
        """Return committed users (read-only for assertions)."""
        return deepcopy(self._committed)

    @property
    def staged(self) -> dict[int, User]:
        """Return staged users (read-only for assertions)."""
        return deepcopy(self._staged)


class InMemoryRefreshSessionRepository(RefreshSessionRepository):
    """In-memory refresh-session repository with token-hash indexing."""

    def __init__(self) -> None:
        """Initialize empty committed and staged storage."""
        self._committed: dict[int, RefreshSession] = {}
        self._staged: dict[int, RefreshSession] = {}

    async def get(self, session_id: int) -> RefreshSession | None:
        """Return a staged or committed session by ID."""
        if session_id in self._staged:
            return deepcopy(self._staged[session_id])
        return deepcopy(self._committed.get(session_id))

    async def get_by_token_hash(self, token_hash: str) -> RefreshSession | None:
        """Return a session by token hash."""
        for session in {**self._committed, **self._staged}.values():
            if session.token_hash == token_hash:
                return deepcopy(session)
        return None

    async def add(self, session: RefreshSession) -> None:
        """Stage a session for commit."""
        self._staged[session.id] = deepcopy(session)

    async def save(self, entity: RefreshSession) -> None:
        """Stage an explicit aggregate update."""
        self._staged[entity.id] = deepcopy(entity)

    async def list_by_family(self, family_id: str) -> list[RefreshSession]:
        """Return all sessions in a family."""
        return [
            deepcopy(session)
            for session in {**self._committed, **self._staged}.values()
            if session.family_id == family_id
        ]

    def commit(self) -> None:
        """Move staged sessions to committed storage."""
        self._committed.update(deepcopy(self._staged))
        self._staged.clear()

    def rollback(self) -> None:
        """Discard staged sessions."""
        self._staged.clear()

    @property
    def committed(self) -> dict[int, RefreshSession]:
        """Return committed sessions (read-only for assertions)."""
        return deepcopy(self._committed)

    @property
    def staged(self) -> dict[int, RefreshSession]:
        """Return staged sessions (read-only for assertions)."""
        return deepcopy(self._staged)


class FakeLoginLimiter(LoginLimiter):
    """Deterministic login-attempt counter for unit tests."""

    def __init__(self, limit: int = 5) -> None:
        """Initialize with a limit."""
        self.limit = limit
        self._attempts: dict[str, int] = {}

    async def record_attempt(self, email: str) -> int:
        """Increment the attempt count for an email."""
        normalized = email.strip().lower()
        self._attempts[normalized] = self._attempts.get(normalized, 0) + 1
        return self._attempts[normalized]

    def is_limited(self, email: str) -> bool:
        """Return True when attempts meet or exceed the limit."""
        return self._attempts.get(email.strip().lower(), 0) >= self.limit

    def reset(self, email: str) -> None:
        """Clear attempts for an email."""
        self._attempts.pop(email.strip().lower(), None)


__all__ = [
    "InMemoryUserRepository",
    "InMemoryRefreshSessionRepository",
    "FakeLoginLimiter",
]
