"""Unit tests for production security adapters.

These tests verify that password hashing, JWT signing, refresh-token hashing,
and refresh-token generation behave correctly with deterministic injected
randomness and time. Hash outputs must not expose plaintext secrets.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from bovis.infrastructure.adapters.security import (
    JWTTokenService,
    PwdlibPasswordHasher,
)
from bovis.infrastructure.fakes import FixedClock


def _jwt_service(
    *,
    now: datetime | None = None,
    refresh_generator: Callable[[], str] | None = None,
    secret: str = "a-very-strong-secret-for-unit-tests-only",
) -> JWTTokenService:
    fixed_now = now or (datetime.now(UTC) - timedelta(minutes=1))
    clock = FixedClock(
        today=fixed_now.date(),
        current_datetime=fixed_now,
    )
    return JWTTokenService(
        secret=secret,
        access_token_expire_minutes=15,
        clock=clock,
        refresh_token_generator=refresh_generator,
    )


class TestPwdlibPasswordHasher:
    """Argon2 password hashing through pwdlib."""

    def test_hash_does_not_contain_plaintext(self) -> None:
        hasher = PwdlibPasswordHasher()
        password = "a-very-secret-password"
        hashed = hasher.hash(password)
        assert password not in hashed
        assert hashed.startswith("$argon2")

    def test_verify_matches_hash(self) -> None:
        hasher = PwdlibPasswordHasher()
        password = "correct-horse-battery-staple"
        hashed = hasher.hash(password)
        assert hasher.verify(password, hashed)
        assert not hasher.verify("wrong-password", hashed)


class TestJWTTokenService:
    """Signed access tokens and opaque refresh-token hashing."""

    def test_access_token_encodes_user_id_and_admin_flag(self) -> None:
        service = _jwt_service()
        token = service.encode_access_token(user_id=42, is_admin=True)
        decoded = service.decode_access_token(token)
        assert decoded is not None
        assert decoded["user_id"] == 42
        assert decoded["is_admin"] is True
        assert decoded["sub"] == "42"
        assert decoded["type"] == "access"

    def test_access_token_expires_after_configured_minutes(self) -> None:
        now = datetime.now(UTC) - timedelta(minutes=1)
        service = _jwt_service(now=now)
        token = service.encode_access_token(user_id=1, is_admin=False)
        decoded = service.decode_access_token(token)
        assert decoded is not None
        expected_exp = now + timedelta(minutes=15)
        assert decoded["exp"] == int(expected_exp.timestamp())

    def test_decode_invalid_token_returns_none(self) -> None:
        service = _jwt_service()
        assert service.decode_access_token("not-a-valid-token") is None

    def test_decode_with_wrong_secret_returns_none(self) -> None:
        service = _jwt_service()
        token = service.encode_access_token(user_id=1, is_admin=False)
        other_service = JWTTokenService(
            secret="a-different-very-strong-secret-for-unit-tests-only",
            access_token_expire_minutes=15,
            clock=FixedClock(today=datetime(2026, 1, 15).date()),
        )
        assert other_service.decode_access_token(token) is None

    def test_expired_token_returns_none(self) -> None:
        past = datetime(2020, 1, 15, 8, 0, tzinfo=UTC)
        service = _jwt_service(now=past)
        token = service.encode_access_token(user_id=1, is_admin=False)
        assert service.decode_access_token(token) is None

    def test_refresh_token_hash_is_deterministic(self) -> None:
        service = _jwt_service()
        token = "opaque-refresh-token"
        hash1 = service.hash_refresh_token(token)
        hash2 = service.hash_refresh_token(token)
        assert hash1 == hash2
        assert len(hash1) == 64  # SHA-256 hex digest
        assert token not in hash1

    def test_refresh_token_generator_uses_injected_randomness(self) -> None:
        counter = 0

        def generator() -> str:
            nonlocal counter
            counter += 1
            return f"deterministic-refresh-{counter}"

        service = _jwt_service(refresh_generator=generator)
        assert service.create_refresh_token() == "deterministic-refresh-1"
        assert service.create_refresh_token() == "deterministic-refresh-2"

    def test_default_refresh_token_is_opaque_and_unique(self) -> None:
        service = _jwt_service()
        token1 = service.create_refresh_token()
        token2 = service.create_refresh_token()
        assert token1
        assert token1 != token2
        assert len(token1) >= 32
