"""Production security adapters.

Password hashing uses pwdlib with Argon2id. Access tokens are signed JWTs with
configurable expiry. Refresh tokens are opaque random values; only their SHA-256
hashes are persisted.

Randomness and time are injected so unit tests can be deterministic.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash

from bovis.application.ports import Clock, PasswordHasher, TokenService


class PwdlibPasswordHasher(PasswordHasher):
    """Argon2 password hashing through pwdlib."""

    def __init__(self, hasher: PasswordHash | None = None) -> None:
        """Initialize with a pwdlib PasswordHash instance.

        When *hasher* is omitted, the recommended Argon2id configuration is
        used. Tests may supply a faster configuration.
        """
        self._hasher = hasher or PasswordHash.recommended()

    def hash(self, password: str) -> str:
        """Return an Argon2 hash of the plaintext password."""
        return self._hasher.hash(password)

    def verify(self, password: str, hashed: str) -> bool:
        """Return True when the password matches the stored hash."""
        return self._hasher.verify(password, hashed)


class JWTTokenService(TokenService):
    """Signed JWT access tokens and opaque rotating refresh tokens."""

    def __init__(
        self,
        secret: str,
        access_token_expire_minutes: int,
        clock: Clock,
        refresh_token_generator: Callable[[], str] | None = None,
        algorithm: str = "HS256",
    ) -> None:
        """Initialize with signing secret, expiry, clock, and random source.

        Args:
            secret: Symmetric signing secret. Must be strong and unique per
                environment.
            access_token_expire_minutes: Lifetime of access tokens.
            clock: Time source for issued-at and expiry claims.
            refresh_token_generator: Callable returning a new opaque refresh
                token string. Defaults to ``secrets.token_urlsafe(32)``.
            algorithm: JWT signing algorithm.
        """
        self._secret = secret
        self._access_token_expire_minutes = access_token_expire_minutes
        self._clock = clock
        self._refresh_token_generator = refresh_token_generator or (
            lambda: secrets.token_urlsafe(32)
        )
        self._algorithm = algorithm

    def encode_access_token(self, user_id: int, is_admin: bool) -> str:
        """Return a signed access token containing user identity claims."""
        now = self._clock.now()
        iat = int(now.timestamp())
        expires_at = now + timedelta(minutes=self._access_token_expire_minutes)
        exp = int(expires_at.timestamp())
        payload = {
            "sub": str(user_id),
            "user_id": user_id,
            "is_admin": is_admin,
            "iat": iat,
            "exp": exp,
            "type": "access",
        }
        return jwt.encode(payload, self._secret, algorithm=self._algorithm)

    def decode_access_token(self, token: str) -> dict[str, Any] | None:
        """Decode and verify a token, returning its payload or None."""
        try:
            return jwt.decode(
                token,
                self._secret,
                algorithms=[self._algorithm],
                options={"require": ["exp", "iat", "sub"]},
            )
        except jwt.PyJWTError:
            return None

    def create_refresh_token(self) -> str:
        """Return a new opaque refresh token value."""
        return self._refresh_token_generator()

    def hash_refresh_token(self, token: str) -> str:
        """Return a deterministic SHA-256 hash of the refresh token."""
        return hashlib.sha256(token.encode("utf-8")).hexdigest()


__all__ = ["PwdlibPasswordHasher", "JWTTokenService"]
