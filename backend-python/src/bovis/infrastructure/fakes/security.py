"""Fake security adapters for unit tests."""

from __future__ import annotations

from typing import Any

from bovis.application.ports import PasswordHasher, TokenService


class FakePasswordHasher(PasswordHasher):
    """Deterministic password hasher that does not use a real algorithm."""

    def __init__(self, fixed_result: str = "hashed") -> None:
        """Initialize with a fixed hash value."""
        self.fixed_result = fixed_result

    def hash(self, password: str) -> str:
        """Return a deterministic placeholder hash."""
        return f"{self.fixed_result}:{password}"

    def verify(self, password: str, hashed: str) -> bool:
        """Return True when the password matches the stored placeholder."""
        return hashed == self.hash(password)


class FakeTokenService(TokenService):
    """Deterministic token service for unit tests."""

    def __init__(self, secret: str = "secret") -> None:
        """Initialize with a deterministic secret."""
        self.secret = secret
        self._refresh_counter = 0

    def encode_access_token(self, user_id: int, is_admin: bool) -> str:
        """Return a deterministic access token string."""
        return f"access-{user_id}-{is_admin}-{self.secret}"

    def decode_access_token(self, token: str) -> dict[str, Any] | None:
        """Decode a token previously issued by this fake service."""
        prefix = "access-"
        if not token.startswith(prefix):
            return None
        remainder = token[len(prefix) :]
        parts = remainder.rsplit(f"-{self.secret}", 1)
        if len(parts) != 2:
            return None
        user_part, admin_part = parts[0].rsplit("-", 1)
        return {
            "user_id": int(user_part),
            "is_admin": admin_part == "True",
        }

    def create_refresh_token(self) -> str:
        """Return a deterministic refresh token."""
        self._refresh_counter += 1
        return f"refresh-{self._refresh_counter}"

    def hash_refresh_token(self, token: str) -> str:
        """Return a deterministic hash of the refresh token."""
        return f"hash:{token}"
