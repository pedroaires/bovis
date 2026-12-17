"""Identity application use cases.

Command handlers for authentication, token lifecycle, and user administration.
All dependencies are injected as application ports so unit tests can use fakes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import NoReturn

from bovis.application.context import CommandContext
from bovis.application.ports import (
    Clock,
    Identifier,
    LoginLimiter,
    PasswordHasher,
    RefreshSessionRepository,
    TokenService,
    UserRepository,
)
from bovis.application.ports import (
    User as UserEntity,
)
from bovis.application.snapshots import audit_snapshot
from bovis.domain.errors import ValidationError
from bovis.domain.identity import (
    AuthenticationError,
    AuthorizationError,
    EmailInUseError,
    FirstAdminAlreadyExistsError,
    RateLimitedError,
    RefreshReuseError,
    RefreshSession,
    User,
    UserNotFoundError,
    normalize_email,
)

MIN_PASSWORD_LENGTH = 8
DEFAULT_REFRESH_TOKEN_EXPIRE_DAYS = 7


def _validate_password(password: str) -> None:
    """Reject passwords that do not meet the minimum length policy."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(
            f"password must be at least {MIN_PASSWORD_LENGTH} characters",
        )


async def _require_admin(context: CommandContext, users: UserRepository) -> UserEntity:
    """Return the actor user after verifying administrator rights."""
    actor = await users.get(context.actor_id)
    if actor is None or not actor.is_admin:
        raise AuthorizationError("administrator access required")
    return actor


class CreateUser:
    """Administrator creates a new user account."""

    def __init__(
        self,
        users: UserRepository,
        password_hasher: PasswordHasher,
        identifier: Identifier,
        clock: Clock,
    ) -> None:
        """Initialize with required ports."""
        self._users = users
        self._password_hasher = password_hasher
        self._identifier = identifier
        self._clock = clock

    async def __call__(
        self,
        context: CommandContext,
        *,
        email: str,
        display_name: str,
        password: str,
        is_admin: bool,
    ) -> UserEntity:
        """Create a user after validating admin rights and uniqueness."""
        await _require_admin(context, self._users)
        _validate_password(password)
        normalized = normalize_email(email)
        existing = await self._users.get_by_normalized_email(normalized)
        if existing is not None:
            raise EmailInUseError("email already in use")
        now = self._clock.now()
        user = User(
            id=self._identifier.next_id(),
            email=email.strip(),
            normalized_email=normalized,
            display_name=display_name.strip(),
            password_hash=self._password_hasher.hash(password),
            is_admin=is_admin,
            active=True,
            created_at=now,
            updated_at=now,
        )
        await self._users.add(user)
        return user


class AuthenticateUser:
    """Authenticate an active user and issue tokens."""

    def __init__(
        self,
        users: UserRepository,
        refresh_sessions: RefreshSessionRepository,
        password_hasher: PasswordHasher,
        token_service: TokenService,
        identifier: Identifier,
        clock: Clock,
        limiter: LoginLimiter,
        refresh_token_expire_days: int = DEFAULT_REFRESH_TOKEN_EXPIRE_DAYS,
    ) -> None:
        """Initialize with required ports."""
        self._users = users
        self._refresh_sessions = refresh_sessions
        self._password_hasher = password_hasher
        self._token_service = token_service
        self._identifier = identifier
        self._clock = clock
        self._limiter = limiter
        self._refresh_token_expire_days = refresh_token_expire_days

    def _fail_authentication(self, email: str) -> NoReturn:
        """Record a failed attempt and raise a uniform authentication error."""
        raise AuthenticationError("invalid credentials")

    async def __call__(self, email: str, password: str) -> dict[str, object]:
        """Verify credentials and issue access/refresh tokens."""
        normalized = normalize_email(email)
        if self._limiter.is_limited(normalized):
            raise RateLimitedError("too many failed login attempts")

        user = await self._users.get_by_normalized_email(normalized)
        if user is None:
            await self._limiter.record_attempt(normalized)
            self._fail_authentication(email)

        if not self._password_hasher.verify(password, user.password_hash):
            await self._limiter.record_attempt(normalized)
            self._fail_authentication(email)

        if not user.can_login():
            await self._limiter.record_attempt(normalized)
            self._fail_authentication(email)

        # Successful authentication resets abuse counter.
        self._limiter.reset(normalized)

        now = self._clock.now()
        refresh_token = self._token_service.create_refresh_token()
        family_id = str(self._identifier.next_id())
        session = RefreshSession(
            id=self._identifier.next_id(),
            user_id=user.id,
            token_hash=self._token_service.hash_refresh_token(refresh_token),
            family_id=family_id,
            created_at=now,
            expires_at=now + timedelta(days=self._refresh_token_expire_days),
        )
        await self._refresh_sessions.add(session)

        access_token = self._token_service.encode_access_token(user.id, user.is_admin)
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "user": audit_snapshot(user),
        }


@dataclass(frozen=True)
class RefreshRejection:
    """Expected security outcome: commit revocation before returning rejection."""

    code: str = "REFRESH_REUSE"
    detail: str = "refresh token reused"


class RefreshAccessToken:
    """Rotate a refresh token and issue a new access token."""

    def __init__(
        self,
        users: UserRepository,
        refresh_sessions: RefreshSessionRepository,
        token_service: TokenService,
        identifier: Identifier,
        clock: Clock,
        refresh_token_expire_days: int = DEFAULT_REFRESH_TOKEN_EXPIRE_DAYS,
    ) -> None:
        """Initialize with required ports."""
        self._users = users
        self._refresh_sessions = refresh_sessions
        self._token_service = token_service
        self._identifier = identifier
        self._clock = clock
        self._refresh_token_expire_days = refresh_token_expire_days

    async def _revoke_family(self, family_id: str) -> None:
        """Revoke every session in a token family."""
        sessions = await self._refresh_sessions.list_by_family(family_id)
        for session in sessions:
            if not session.revoked:
                session.revoke()
                await self._refresh_sessions.save(session)

    async def execute(self, refresh_token: str) -> dict[str, object] | RefreshRejection:
        """Production boundary: reuse is a committed security outcome, not rollback."""
        try:
            return await self(refresh_token)
        except RefreshReuseError:
            return RefreshRejection()

    async def __call__(self, refresh_token: str) -> dict[str, object]:
        """Validate refresh token, rotate it, and return new tokens."""
        token_hash = self._token_service.hash_refresh_token(refresh_token)
        session = await self._refresh_sessions.get_by_token_hash(token_hash)
        if session is None:
            raise AuthenticationError("invalid refresh token")

        if session.revoked:
            await self._revoke_family(session.family_id)
            raise RefreshReuseError("refresh token reused")

        now = self._clock.now()
        if session.is_expired(now):
            raise AuthenticationError("invalid refresh token")

        user = await self._users.get(session.user_id)
        if user is None or not user.can_login():
            raise AuthenticationError("invalid refresh token")

        session.revoke(rotated_at=now)
        await self._refresh_sessions.save(session)

        new_refresh_token = self._token_service.create_refresh_token()
        new_session = RefreshSession(
            id=self._identifier.next_id(),
            user_id=user.id,
            token_hash=self._token_service.hash_refresh_token(new_refresh_token),
            family_id=session.family_id,
            created_at=now,
            expires_at=now + timedelta(days=self._refresh_token_expire_days),
        )
        await self._refresh_sessions.add(new_session)

        access_token = self._token_service.encode_access_token(user.id, user.is_admin)
        return {
            "access_token": access_token,
            "refresh_token": new_refresh_token,
            "user": audit_snapshot(user),
        }


class Logout:
    """Revoke a refresh session."""

    def __init__(
        self,
        refresh_sessions: RefreshSessionRepository,
        token_service: TokenService,
        clock: Clock,
    ) -> None:
        """Initialize with required ports."""
        self._refresh_sessions = refresh_sessions
        self._token_service = token_service
        self._clock = clock

    async def __call__(self, refresh_token: str) -> None:
        """Revoke the session matching the token hash, if any."""
        token_hash = self._token_service.hash_refresh_token(refresh_token)
        session = await self._refresh_sessions.get_by_token_hash(token_hash)
        if session is None:
            return
        now = self._clock.now()
        if not session.is_expired(now):
            session.revoke(rotated_at=now)
            await self._refresh_sessions.save(session)


class GetCurrentUser:
    """Return public fields for the authenticated user."""

    def __init__(self, users: UserRepository) -> None:
        """Initialize with user repository."""
        self._users = users

    async def __call__(self, user_id: int) -> dict[str, object]:
        """Return public user fields."""
        user = await self._users.get(user_id)
        if user is None:
            raise UserNotFoundError("user not found")
        return audit_snapshot(user)


class ListUsers:
    """List all user accounts (administrators only)."""

    def __init__(self, users: UserRepository) -> None:
        """Initialize with user repository."""
        self._users = users

    async def __call__(self, context: CommandContext) -> list[dict[str, object]]:
        """Return all users after validating admin rights."""
        await _require_admin(context, self._users)
        users = await self._users.list()
        return [audit_snapshot(user) for user in users]


class UpdateUser:
    """Update user metadata and active state (administrators only)."""

    def __init__(self, users: UserRepository) -> None:
        """Initialize with user repository."""
        self._users = users

    async def __call__(
        self,
        context: CommandContext,
        *,
        user_id: int,
        version: int | None = None,
        display_name: str | None = None,
        is_admin: bool | None = None,
        active: bool | None = None,
    ) -> UserEntity:
        """Update a user after validating admin rights."""
        await _require_admin(context, self._users)
        user = await self._users.get(user_id)
        if user is None:
            raise UserNotFoundError("user not found")
        if version is not None and version != user.version:
            from bovis.domain.cattle import StaleVersionError

            raise StaleVersionError("stale version")
        if active is True:
            user.enable()
        elif active is False:
            user.disable()
        user.update(display_name=display_name, is_admin=is_admin)
        await self._users.save(user)
        return user


class BootstrapFirstAdmin:
    """Create the first administrator when no users exist."""

    def __init__(
        self,
        users: UserRepository,
        password_hasher: PasswordHasher,
        identifier: Identifier,
        clock: Clock,
    ) -> None:
        """Initialize with required ports."""
        self._users = users
        self._password_hasher = password_hasher
        self._identifier = identifier
        self._clock = clock

    async def __call__(
        self,
        *,
        email: str,
        display_name: str,
        password: str,
    ) -> UserEntity:
        """Create the first administrator account."""
        existing = await self._users.list()
        if existing:
            raise FirstAdminAlreadyExistsError("first administrator already exists")
        _validate_password(password)
        normalized = normalize_email(email)
        now = self._clock.now()
        user = User(
            id=self._identifier.next_id(),
            email=email.strip(),
            normalized_email=normalized,
            display_name=display_name.strip(),
            password_hash=self._password_hasher.hash(password),
            is_admin=True,
            active=True,
            created_at=now,
            updated_at=now,
        )
        await self._users.add(user)
        return user


__all__ = [
    "CreateUser",
    "AuthenticateUser",
    "RefreshAccessToken",
    "Logout",
    "GetCurrentUser",
    "ListUsers",
    "UpdateUser",
    "BootstrapFirstAdmin",
    "MIN_PASSWORD_LENGTH",
]
