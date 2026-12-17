"""Failing unit tests for identity domain models.

These tests define expected user and refresh-session invariants before the
application use cases are implemented.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from bovis.application.snapshots import audit_snapshot
from bovis.domain.errors import ValidationError
from bovis.domain.identity import (
    AuthenticationError,
    AuthorizationError,
    EmailInUseError,
    RateLimitedError,
    RefreshReuseError,
    RefreshSession,
    User,
    UserNotFoundError,
    normalize_email,
)


class TestNormalizeEmail:
    """Emails are normalized for stable identity and uniqueness."""

    def test_lowercases_input(self) -> None:
        assert normalize_email("Admin@Example.COM") == "admin@example.com"

    def test_strips_whitespace(self) -> None:
        assert normalize_email("  user@example.com  ") == "user@example.com"

    def test_empty_email_rejected(self) -> None:
        with pytest.raises(ValidationError):
            normalize_email("   ")

    def test_invalid_email_rejected(self) -> None:
        with pytest.raises(ValidationError):
            normalize_email("not-an-email")


class TestUser:
    """User accounts enforce normalized emails and required fields."""

    def _valid_user(self, **overrides: object) -> User:
        defaults = {
            "id": 1,
            "email": "user@example.com",
            "normalized_email": "user@example.com",
            "display_name": "Test User",
            "password_hash": "hash",
            "created_at": datetime(2026, 1, 15, 10, 0),
            "updated_at": datetime(2026, 1, 15, 10, 0),
        }
        defaults.update(overrides)
        return User(**defaults)

    def test_user_requires_positive_id(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_user(id=0)

    def test_user_requires_email(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_user(email="")

    def test_user_requires_normalized_email(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_user(normalized_email="")

    def test_user_requires_display_name(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_user(display_name="   ")

    def test_user_requires_password_hash(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_user(password_hash="")

    def test_user_defaults_to_active_non_admin(self) -> None:
        user = self._valid_user()
        assert user.active
        assert not user.is_admin

    def test_disable_makes_inactive_and_bumps_version(self) -> None:
        user = self._valid_user(version=3)
        user.disable()
        assert not user.active
        assert user.version == 4

    def test_enable_makes_active_and_bumps_version(self) -> None:
        user = self._valid_user(active=False, version=2)
        user.enable()
        assert user.active
        assert user.version == 3

    def test_update_display_name(self) -> None:
        user = self._valid_user(version=1)
        user.update(display_name="New Name")
        assert user.display_name == "New Name"
        assert user.version == 2

    def test_update_preserves_existing_blank_name_behavior(self) -> None:
        user = self._valid_user()
        user.update(display_name="   ")
        assert user.display_name == ""
        assert user.version == 2

    def test_update_admin_flag(self) -> None:
        user = self._valid_user()
        user.update(is_admin=True)
        assert user.is_admin

    def test_can_login_requires_active(self) -> None:
        active_user = self._valid_user()
        disabled_user = self._valid_user(active=False)
        assert active_user.can_login()
        assert not disabled_user.can_login()

    def test_public_dict_excludes_password_hash(self) -> None:
        user = self._valid_user()
        public = audit_snapshot(user)
        assert "password_hash" not in public
        assert public["email"] == "user@example.com"


class TestRefreshSession:
    """Refresh sessions enforce expiry and revocation invariants."""

    def _valid_session(
        self,
        *,
        revoked: bool = False,
        rotated_at: datetime | None = None,
        **overrides: object,
    ) -> RefreshSession:
        defaults = {
            "id": 1,
            "user_id": 1,
            "token_hash": "hash",
            "family_id": "family-1",
            "expires_at": datetime(2026, 1, 16, 10, 0),
            "created_at": datetime(2026, 1, 15, 10, 0),
            "revoked": revoked,
            "rotated_at": rotated_at,
        }
        defaults.update(overrides)
        return RefreshSession(**defaults)

    def test_session_requires_positive_id(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_session(id=0)

    def test_session_requires_positive_user_id(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_session(user_id=0)

    def test_session_requires_token_hash(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_session(token_hash="")

    def test_session_requires_family_id(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_session(family_id="")

    def test_expires_at_must_be_after_created_at(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_session(
                created_at=datetime(2026, 1, 15, 10, 0),
                expires_at=datetime(2026, 1, 15, 10, 0),
            )

    def test_revoke_marks_revoked(self) -> None:
        session = self._valid_session()
        session.revoke(rotated_at=datetime(2026, 1, 15, 11, 0))
        assert session.revoked
        assert session.rotated_at == datetime(2026, 1, 15, 11, 0)

    def test_is_expired_past_expiry(self) -> None:
        session = self._valid_session(expires_at=datetime(2026, 1, 15, 12, 0))
        assert session.is_expired(datetime(2026, 1, 15, 13, 0))

    def test_is_not_expired_before_expiry(self) -> None:
        session = self._valid_session(expires_at=datetime(2026, 1, 15, 12, 0))
        assert not session.is_expired(datetime(2026, 1, 15, 11, 0))

    def test_is_usable_requires_valid_and_not_revoked(self) -> None:
        session = self._valid_session(expires_at=datetime(2026, 1, 15, 12, 0))
        assert session.is_usable(datetime(2026, 1, 15, 11, 0))

    def test_is_usable_false_when_revoked(self) -> None:
        session = self._valid_session(revoked=True)
        assert not session.is_usable(datetime(2026, 1, 15, 11, 0))

    def test_is_usable_false_when_expired(self) -> None:
        session = self._valid_session(expires_at=datetime(2026, 1, 15, 12, 0))
        assert not session.is_usable(datetime(2026, 1, 15, 13, 0))


class TestIdentityErrors:
    """Identity errors carry stable English codes."""

    def test_authentication_error_code(self) -> None:
        assert AuthenticationError("bad credentials").code == "AUTHENTICATION_FAILED"

    def test_authorization_error_code(self) -> None:
        assert AuthorizationError("forbidden").code == "NOT_PERMITTED"

    def test_email_in_use_error_code(self) -> None:
        assert EmailInUseError("in use").code == "EMAIL_IN_USE"

    def test_user_not_found_error_code(self) -> None:
        assert UserNotFoundError("missing").code == "USER_NOT_FOUND"

    def test_refresh_reuse_error_code(self) -> None:
        assert RefreshReuseError("reuse").code == "REFRESH_REUSE"

    def test_rate_limited_error_code(self) -> None:
        assert RateLimitedError("slow down").code == "RATE_LIMITED"
