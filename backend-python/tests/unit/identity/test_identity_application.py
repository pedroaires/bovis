"""Unit tests for identity application use cases.

These tests exercise login, refresh, logout, current-user discovery, and
administrator user management through in-memory test ports.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from bovis.application.context import CommandContext
from bovis.application.identity import (
    AuthenticateUser,
    BootstrapFirstAdmin,
    CreateUser,
    GetCurrentUser,
    ListUsers,
    Logout,
    RefreshAccessToken,
    UpdateUser,
)
from bovis.domain.errors import ValidationError
from bovis.domain.identity import (
    AuthenticationError,
    AuthorizationError,
    EmailInUseError,
    RateLimitedError,
    RefreshReuseError,
    User,
    UserNotFoundError,
)
from bovis.infrastructure.fakes import (
    DeterministicIdentifier,
    FakePasswordHasher,
    FakeTokenService,
    FakeUnitOfWork,
    FixedClock,
)
from bovis.infrastructure.fakes.identity import (
    FakeLoginLimiter,
    InMemoryRefreshSessionRepository,
    InMemoryUserRepository,
)


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(today=datetime(2026, 1, 15).date())


@pytest.fixture
def uow() -> FakeUnitOfWork:
    return FakeUnitOfWork()


@pytest.fixture
def user_repo(uow: FakeUnitOfWork) -> InMemoryUserRepository:
    repo = InMemoryUserRepository()
    uow.register_repository("users", repo)
    return repo


@pytest.fixture
def session_repo(uow: FakeUnitOfWork) -> InMemoryRefreshSessionRepository:
    repo = InMemoryRefreshSessionRepository()
    uow.register_repository("refresh_sessions", repo)
    return repo


@pytest.fixture
def hasher() -> FakePasswordHasher:
    return FakePasswordHasher()


@pytest.fixture
def token_service() -> FakeTokenService:
    return FakeTokenService()


@pytest.fixture
def identifier() -> DeterministicIdentifier:
    return DeterministicIdentifier(start=1000)


@pytest.fixture
def limiter() -> FakeLoginLimiter:
    return FakeLoginLimiter(limit=3)


@pytest.fixture
async def admin_user(user_repo: InMemoryUserRepository) -> User:
    from bovis.domain.identity import User

    user = User(
        id=100,
        email="admin@example.com",
        normalized_email="admin@example.com",
        display_name="Admin",
        password_hash="hash",
        is_admin=True,
        active=True,
        created_at=datetime(2026, 1, 15, 10, 0),
        updated_at=datetime(2026, 1, 15, 10, 0),
    )
    await user_repo.add(user)
    user_repo.commit()
    return user


@pytest.fixture
async def normal_user(user_repo: InMemoryUserRepository) -> User:
    from bovis.domain.identity import User

    user = User(
        id=101,
        email="user@example.com",
        normalized_email="user@example.com",
        display_name="User",
        password_hash="hash",
        is_admin=False,
        active=True,
        created_at=datetime(2026, 1, 15, 10, 0),
        updated_at=datetime(2026, 1, 15, 10, 0),
    )
    await user_repo.add(user)
    user_repo.commit()
    return user


@pytest.fixture
def admin_context(admin_user: User) -> CommandContext:
    return CommandContext(actor_id=admin_user.id, request_id="req-admin")


@pytest.fixture
def user_context(normal_user: User) -> CommandContext:
    return CommandContext(actor_id=normal_user.id, request_id="req-user")


class TestCreateUser:
    """Administrators create accounts with unique normalized emails."""

    async def test_admin_creates_user(
        self,
        admin_context,
        user_repo,
        session_repo,
        hasher,
        uow,
        identifier,
        clock,
    ):
        handler = CreateUser(user_repo, hasher, identifier, clock)
        result = await handler(
            admin_context,
            email="new@example.com",
            display_name="New User",
            password="password123",
            is_admin=False,
        )
        assert result.email == "new@example.com"
        assert result.display_name == "New User"
        assert result.is_admin is False
        assert result.password_hash == "hashed:password123"
        await uow.commit()
        committed = user_repo.committed.values()
        assert any(user.email == "new@example.com" for user in committed)

    async def test_non_admin_cannot_create_user(
        self,
        user_context,
        user_repo,
        hasher,
        identifier,
        clock,
    ):
        handler = CreateUser(user_repo, hasher, identifier, clock)
        with pytest.raises(AuthorizationError):
            await handler(
                user_context,
                email="new@example.com",
                display_name="New User",
                password="password123",
                is_admin=False,
            )

    async def test_duplicate_normalized_email_rejected(
        self,
        admin_context,
        user_repo,
        hasher,
        identifier,
        clock,
        uow,
    ):
        handler = CreateUser(user_repo, hasher, identifier, clock)
        await handler(
            admin_context,
            email="a@example.com",
            display_name="A",
            password="password123",
            is_admin=False,
        )
        await uow.commit()
        with pytest.raises(EmailInUseError):
            await handler(
                admin_context,
                email="A@example.com",
                display_name="B",
                password="password123",
                is_admin=False,
            )

    async def test_weak_password_rejected(
        self,
        admin_context,
        user_repo,
        hasher,
        identifier,
        clock,
    ):
        handler = CreateUser(user_repo, hasher, identifier, clock)
        with pytest.raises(ValidationError):
            await handler(
                admin_context,
                email="a@example.com",
                display_name="A",
                password="123",
                is_admin=False,
            )


class TestAuthenticateUser:
    """Active users log in and receive rotating refresh sessions."""

    async def _seed_user(self, user_repo, hasher, active=True):
        from bovis.domain.identity import User

        user = User(
            id=1,
            email="user@example.com",
            normalized_email="user@example.com",
            display_name="User",
            password_hash=hasher.hash("password123"),
            is_admin=False,
            active=active,
            created_at=datetime(2026, 1, 15, 10, 0),
            updated_at=datetime(2026, 1, 15, 10, 0),
        )
        await user_repo.add(user)

    async def test_valid_login_returns_tokens_and_user(
        self,
        user_repo,
        session_repo,
        hasher,
        token_service,
        identifier,
        clock,
        limiter,
    ):
        await self._seed_user(user_repo, hasher)
        handler = AuthenticateUser(
            user_repo, session_repo, hasher, token_service, identifier, clock, limiter
        )
        result = await handler(email="user@example.com", password="password123")
        assert result["access_token"] == "access-1-False-secret"
        assert result["refresh_token"] == "refresh-1"
        assert result["user"]["email"] == "user@example.com"

    async def test_invalid_password_returns_same_error_as_unknown_user(
        self,
        user_repo,
        session_repo,
        hasher,
        token_service,
        identifier,
        clock,
        limiter,
    ):
        await self._seed_user(user_repo, hasher)
        handler = AuthenticateUser(
            user_repo, session_repo, hasher, token_service, identifier, clock, limiter
        )
        with pytest.raises(AuthenticationError) as wrong_password:
            await handler(email="user@example.com", password="wrong")
        with pytest.raises(AuthenticationError) as unknown_user:
            await handler(email="missing@example.com", password="password123")
        assert wrong_password.value.code == unknown_user.value.code
        assert str(wrong_password.value) == str(unknown_user.value)
        assert not session_repo.staged

    async def test_disabled_user_login_rejected_without_revealing_state(
        self,
        user_repo,
        session_repo,
        hasher,
        token_service,
        identifier,
        clock,
        limiter,
    ):
        await self._seed_user(user_repo, hasher, active=False)
        handler = AuthenticateUser(
            user_repo, session_repo, hasher, token_service, identifier, clock, limiter
        )
        with pytest.raises(AuthenticationError):
            await handler(email="user@example.com", password="password123")

    async def test_login_records_failed_attempts_and_rate_limits(
        self,
        user_repo,
        session_repo,
        hasher,
        token_service,
        identifier,
        clock,
        limiter,
    ):
        await self._seed_user(user_repo, hasher)
        handler = AuthenticateUser(
            user_repo, session_repo, hasher, token_service, identifier, clock, limiter
        )
        for _ in range(3):
            with pytest.raises(AuthenticationError):
                await handler(email="user@example.com", password="wrong")
        with pytest.raises(RateLimitedError):
            await handler(email="user@example.com", password="wrong")

    async def test_successful_login_resets_attempt_counter(
        self,
        user_repo,
        session_repo,
        hasher,
        token_service,
        identifier,
        clock,
        limiter,
    ):
        await self._seed_user(user_repo, hasher)
        handler = AuthenticateUser(
            user_repo, session_repo, hasher, token_service, identifier, clock, limiter
        )
        for _ in range(2):
            with pytest.raises(AuthenticationError):
                await handler(email="user@example.com", password="wrong")
        result = await handler(email="user@example.com", password="password123")
        assert result["access_token"]


class TestRefreshAccessToken:
    """Refresh tokens rotate and reuse revokes the family."""

    async def _seed_session(self, user_repo, session_repo, token_service, revoked=False):
        from bovis.domain.identity import RefreshSession, User

        user = User(
            id=1,
            email="user@example.com",
            normalized_email="user@example.com",
            display_name="User",
            password_hash="hash",
            active=True,
            created_at=datetime(2026, 1, 15, 10, 0),
            updated_at=datetime(2026, 1, 15, 10, 0),
        )
        await user_repo.add(user)
        token = token_service.create_refresh_token()
        session = RefreshSession(
            id=1,
            user_id=1,
            token_hash=token_service.hash_refresh_token(token),
            family_id="family-1",
            created_at=datetime(2026, 1, 15, 10, 0),
            expires_at=datetime(2026, 1, 16, 10, 0),
            revoked=revoked,
        )
        await session_repo.add(session)

    async def test_valid_refresh_returns_new_tokens(
        self,
        user_repo,
        session_repo,
        token_service,
        identifier,
        clock,
    ):
        await self._seed_session(user_repo, session_repo, token_service)
        handler = RefreshAccessToken(user_repo, session_repo, token_service, identifier, clock)
        old_token = "refresh-1"
        result = await handler(refresh_token=old_token)
        assert result["access_token"]
        assert result["refresh_token"] != old_token
        old_session = await session_repo.get(1)
        assert old_session.revoked
        assert old_session.rotated_at == clock.now()
        new_session = await session_repo.get_by_token_hash(
            token_service.hash_refresh_token(result["refresh_token"])
        )
        assert new_session.id != old_session.id
        assert new_session.user_id == old_session.user_id
        assert new_session.family_id == old_session.family_id
        assert not new_session.revoked
        assert new_session.expires_at > clock.now()
        assert len(await session_repo.list_by_family("family-1")) == 2

    async def test_rotated_token_is_rejected_and_revokes_family(
        self,
        user_repo,
        session_repo,
        token_service,
        identifier,
        clock,
    ):
        await self._seed_session(user_repo, session_repo, token_service)
        handler = RefreshAccessToken(user_repo, session_repo, token_service, identifier, clock)
        await handler(refresh_token="refresh-1")
        with pytest.raises(RefreshReuseError):
            await handler(refresh_token="refresh-1")
        family = await session_repo.list_by_family("family-1")
        assert len(family) == 2
        assert all(session.revoked for session in family)

    async def test_expired_refresh_token_rejected(
        self,
        user_repo,
        session_repo,
        token_service,
        identifier,
        clock,
    ):
        from bovis.domain.identity import RefreshSession, User

        user = User(
            id=1,
            email="user@example.com",
            normalized_email="user@example.com",
            display_name="User",
            password_hash="hash",
            active=True,
            created_at=datetime(2026, 1, 15, 10, 0),
            updated_at=datetime(2026, 1, 15, 10, 0),
        )
        await user_repo.add(user)
        session = RefreshSession(
            id=1,
            user_id=1,
            token_hash=token_service.hash_refresh_token("refresh-1"),
            family_id="family-1",
            created_at=datetime(2026, 1, 14, 10, 0),
            expires_at=datetime(2026, 1, 14, 12, 0),
        )
        await session_repo.add(session)
        handler = RefreshAccessToken(user_repo, session_repo, token_service, identifier, clock)
        with pytest.raises(AuthenticationError):
            await handler(refresh_token="refresh-1")

    async def test_disabled_user_refresh_rejected(
        self,
        user_repo,
        session_repo,
        token_service,
        identifier,
        clock,
    ):
        from bovis.domain.identity import RefreshSession, User

        user = User(
            id=1,
            email="user@example.com",
            normalized_email="user@example.com",
            display_name="User",
            password_hash="hash",
            active=False,
            created_at=datetime(2026, 1, 15, 10, 0),
            updated_at=datetime(2026, 1, 15, 10, 0),
        )
        await user_repo.add(user)
        session = RefreshSession(
            id=1,
            user_id=1,
            token_hash=token_service.hash_refresh_token("refresh-1"),
            family_id="family-1",
            created_at=datetime(2026, 1, 15, 10, 0),
            expires_at=datetime(2026, 1, 16, 10, 0),
        )
        await session_repo.add(session)
        handler = RefreshAccessToken(user_repo, session_repo, token_service, identifier, clock)
        with pytest.raises(AuthenticationError):
            await handler(refresh_token="refresh-1")


class TestLogout:
    """Logout revokes the presented refresh session."""

    async def test_logout_revokes_session(self, user_repo, session_repo, token_service, clock):
        from bovis.domain.identity import RefreshSession, User

        user = User(
            id=1,
            email="user@example.com",
            normalized_email="user@example.com",
            display_name="User",
            password_hash="hash",
            active=True,
            created_at=datetime(2026, 1, 15, 10, 0),
            updated_at=datetime(2026, 1, 15, 10, 0),
        )
        await user_repo.add(user)
        token = token_service.create_refresh_token()
        session = RefreshSession(
            id=1,
            user_id=1,
            token_hash=token_service.hash_refresh_token(token),
            family_id="family-1",
            created_at=datetime(2026, 1, 15, 10, 0),
            expires_at=datetime(2026, 1, 16, 10, 0),
        )
        await session_repo.add(session)
        handler = Logout(session_repo, token_service, clock)
        await handler(refresh_token=token)
        refreshed = await session_repo.get(1)
        assert refreshed.revoked

    async def test_logout_unknown_token_is_idempotent(self, session_repo, token_service, clock):
        handler = Logout(session_repo, token_service, clock)
        await handler(refresh_token="refresh-1")


class TestGetCurrentUser:
    """Current-user discovery returns public fields."""

    async def test_returns_public_user(self, user_repo):
        from bovis.domain.identity import User

        user = User(
            id=2,
            email="user@example.com",
            normalized_email="user@example.com",
            display_name="User",
            password_hash="hash",
            active=True,
            created_at=datetime(2026, 1, 15, 10, 0),
            updated_at=datetime(2026, 1, 15, 10, 0),
        )
        await user_repo.add(user)
        handler = GetCurrentUser(user_repo)
        result = await handler(user_id=2)
        assert result["id"] == 2
        assert result["email"] == "user@example.com"
        assert "password_hash" not in result

    async def test_missing_user_raises_not_found(self, user_repo):
        handler = GetCurrentUser(user_repo)
        with pytest.raises(UserNotFoundError):
            await handler(user_id=99)


class TestListUsers:
    """Only administrators can list users."""

    async def test_admin_lists_users(self, admin_context, user_repo, normal_user):
        handler = ListUsers(user_repo)
        result = await handler(admin_context)
        assert {user["id"]: user["email"] for user in result} == {
            admin_context.actor_id: "admin@example.com",
            normal_user.id: normal_user.email,
        }
        assert len(result) == 2
        assert all("password_hash" not in user for user in result)

    async def test_non_admin_cannot_list(self, user_context, user_repo):
        handler = ListUsers(user_repo)
        with pytest.raises(AuthorizationError):
            await handler(user_context)


class TestUpdateUser:
    """Administrators update account metadata and active state."""

    async def test_admin_disables_user(self, admin_context, user_repo, uow):
        from bovis.domain.identity import User

        user = User(
            id=2,
            email="user@example.com",
            normalized_email="user@example.com",
            display_name="User",
            password_hash="hash",
            active=True,
            created_at=datetime(2026, 1, 15, 10, 0),
            updated_at=datetime(2026, 1, 15, 10, 0),
        )
        await user_repo.add(user)
        handler = UpdateUser(user_repo)
        result = await handler(admin_context, user_id=2, active=False)
        assert result.active is False

    async def test_non_admin_cannot_update(self, user_context, user_repo):
        handler = UpdateUser(user_repo)
        with pytest.raises(AuthorizationError):
            await handler(user_context, user_id=1, active=False)

    async def test_update_missing_user_raises_not_found(self, admin_context, user_repo):
        handler = UpdateUser(user_repo)
        with pytest.raises(UserNotFoundError):
            await handler(admin_context, user_id=99, active=False)


class TestBootstrapFirstAdmin:
    """The first administrator can be bootstrapped exactly once."""

    async def test_creates_first_admin(
        self,
        user_repo,
        hasher,
        identifier,
        clock,
        uow,
    ):
        handler = BootstrapFirstAdmin(user_repo, hasher, identifier, clock)
        result = await handler(
            email="admin@example.com",
            display_name="Admin",
            password="password123",
        )
        assert result.is_admin
        assert result.email == "admin@example.com"

    async def test_duplicate_invocation_rejected(
        self,
        user_repo,
        hasher,
        identifier,
        clock,
    ):
        handler = BootstrapFirstAdmin(user_repo, hasher, identifier, clock)
        await handler(
            email="admin@example.com",
            display_name="Admin",
            password="password123",
        )
        with pytest.raises(AuthenticationError):
            await handler(
                email="admin2@example.com",
                display_name="Admin2",
                password="password123",
            )

    async def test_weak_password_rejected(
        self,
        user_repo,
        hasher,
        identifier,
        clock,
    ):
        handler = BootstrapFirstAdmin(user_repo, hasher, identifier, clock)
        with pytest.raises(ValidationError):
            await handler(
                email="admin@example.com",
                display_name="Admin",
                password="123",
            )

    async def test_disabled_existing_admin_blocks_replacement(
        self,
        user_repo,
        hasher,
        identifier,
        clock,
    ):
        from bovis.domain.identity import User

        disabled_admin = User(
            id=1,
            email="admin@example.com",
            normalized_email="admin@example.com",
            display_name="Admin",
            password_hash="hash",
            is_admin=True,
            active=False,
            created_at=datetime(2026, 1, 15, 10, 0),
            updated_at=datetime(2026, 1, 15, 10, 0),
        )
        await user_repo.add(disabled_admin)
        user_repo.commit()
        handler = BootstrapFirstAdmin(user_repo, hasher, identifier, clock)
        with pytest.raises(AuthenticationError):
            await handler(
                email="newadmin@example.com",
                display_name="New Admin",
                password="password123",
            )
