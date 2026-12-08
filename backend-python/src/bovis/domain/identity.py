"""Identity domain models and errors.

Pure Python entities for users and rotating refresh-token sessions. These models
enforce identity invariants without any infrastructure or framework imports.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from bovis.domain.errors import DomainError, ValidationError


class IdentityError(DomainError):
    """Base class for identity-domain errors."""

    code: str = "IDENTITY_ERROR"


class AuthenticationError(IdentityError):
    """Raised when credentials are invalid or a session cannot be honored."""

    code: str = "AUTHENTICATION_FAILED"


class AuthorizationError(IdentityError):
    """Raised when the actor lacks permission for an operation."""

    code: str = "NOT_PERMITTED"


class EmailInUseError(IdentityError):
    """Raised when a requested email is already assigned to another account."""

    code: str = "EMAIL_IN_USE"


class UserNotFoundError(IdentityError):
    """Raised when a referenced user does not exist."""

    code: str = "USER_NOT_FOUND"


class RefreshReuseError(IdentityError):
    """Raised when a revoked or rotated refresh token is reused."""

    code: str = "REFRESH_REUSE"


class RateLimitedError(IdentityError):
    """Raised when a login rate limit is exceeded."""

    code: str = "RATE_LIMITED"


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(value: str) -> str:
    """Return a lowercased, stripped email address.

    Args:
        value: Raw email value.

    Returns:
        Normalized email string.

    Raises:
        ValidationError: When the value is empty or malformed.
    """
    normalized = value.strip().lower()
    if not normalized:
        raise ValidationError("email is required")
    if not EMAIL_PATTERN.match(normalized):
        raise ValidationError("email format is invalid")
    return normalized


@dataclass
class User:
    """Authenticated user account aggregate root."""

    id: int
    email: str
    normalized_email: str
    display_name: str
    password_hash: str
    created_at: datetime
    updated_at: datetime
    is_admin: bool = False
    active: bool = True
    version: int = 1

    def __post_init__(self) -> None:
        """Validate invariants after construction."""
        if self.id < 1:
            raise ValidationError("user id must be positive")
        if not self.email:
            raise ValidationError("email is required")
        if not self.normalized_email:
            raise ValidationError("normalized email is required")
        if not self.display_name or not self.display_name.strip():
            raise ValidationError("display name is required")
        if not self.password_hash:
            raise ValidationError("password hash is required")
        if self.version < 1:
            raise ValidationError("version must be positive")

    def disable(self) -> None:
        """Mark the account as inactive."""
        self.active = False
        self.version += 1

    def enable(self) -> None:
        """Mark the account as active."""
        self.active = True
        self.version += 1

    def update(self, *, display_name: str | None = None, is_admin: bool | None = None) -> None:
        """Update mutable account metadata."""
        if display_name is not None:
            if not display_name.strip():
                raise ValidationError("display name cannot be empty")
            self.display_name = display_name.strip()
        if is_admin is not None:
            self.is_admin = is_admin
        self.version += 1

    def can_login(self) -> bool:
        """Return True when the account is allowed to authenticate."""
        return self.active

    def public_dict(self) -> dict[str, object]:
        """Return public account fields as a dictionary."""
        return {
            "id": self.id,
            "email": self.email,
            "display_name": self.display_name,
            "is_admin": self.is_admin,
            "active": self.active,
            "version": self.version,
        }


@dataclass
class RefreshSession:
    """Server-tracked refresh-token session.

    Token values themselves are never stored; only deterministic hashes are
    persisted. A family groups sessions that descend from a single login so that
    detected reuse can revoke the whole family.
    """

    id: int
    user_id: int
    token_hash: str
    family_id: str
    expires_at: datetime
    created_at: datetime
    revoked: bool = False
    rotated_at: datetime | None = None

    def __post_init__(self) -> None:
        """Validate invariants after construction."""
        if self.id < 1:
            raise ValidationError("session id must be positive")
        if self.user_id < 1:
            raise ValidationError("user id must be positive")
        if not self.token_hash:
            raise ValidationError("token hash is required")
        if not self.family_id:
            raise ValidationError("family id is required")
        if self.expires_at <= self.created_at:
            raise ValidationError("expires_at must be after created_at")

    def revoke(self, *, rotated_at: datetime | None = None) -> None:
        """Mark this session as revoked."""
        self.revoked = True
        if rotated_at is not None:
            self.rotated_at = rotated_at

    def is_expired(self, now: datetime) -> bool:
        """Return True when the session has passed its expiry."""
        return now >= self.expires_at

    def is_usable(self, now: datetime) -> bool:
        """Return True when the session can be used for refresh or logout."""
        return not self.revoked and not self.is_expired(now)


__all__ = [
    "AuthenticationError",
    "AuthorizationError",
    "EmailInUseError",
    "UserNotFoundError",
    "RefreshReuseError",
    "RateLimitedError",
    "normalize_email",
    "User",
    "RefreshSession",
]
