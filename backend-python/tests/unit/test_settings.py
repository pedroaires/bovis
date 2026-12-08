"""Unit tests for validated environment settings."""

import os
from unittest.mock import patch

import pytest

from bovis.config import Environment, Settings, load_settings


class TestSettingsDefaults:
    """Default development settings load without extra configuration."""

    def test_default_environment_is_development(self) -> None:
        settings = Settings()
        assert settings.environment == Environment.DEVELOPMENT
        assert not settings.is_production

    def test_default_database_url_is_present(self) -> None:
        settings = Settings()
        assert "asyncpg" in settings.database_url

    def test_default_cors_origins_parsed(self) -> None:
        settings = Settings()
        assert settings.cors_origin_list == ["http://localhost:3000"]

    def test_default_page_limits_are_consistent(self) -> None:
        settings = Settings()
        assert settings.default_page_size <= settings.max_page_size

    def test_default_reset_is_disabled(self) -> None:
        settings = Settings()
        assert not settings.allow_schema_reset


class TestProductionValidation:
    """Production rejects unsafe defaults."""

    def test_production_requires_non_default_secret(self) -> None:
        with pytest.raises(ValueError):
            Settings(
                environment=Environment.PRODUCTION,
                secret_key="development-secret-do-not-use-in-production",
            )

    def test_production_accepts_custom_secret(self) -> None:
        settings = Settings(
            environment=Environment.PRODUCTION,
            secret_key="a-production-secret-that-is-long-enough-for-use",
        )
        assert settings.is_production

    def test_production_reset_is_blocked(self) -> None:
        with pytest.raises(ValueError):
            Settings(
                environment=Environment.PRODUCTION,
                secret_key="a-production-secret-that-is-long-enough-for-use",
                allow_schema_reset=True,
            )


class TestCorsParsing:
    """CORS origins are parsed from a comma-separated string."""

    def test_single_origin(self) -> None:
        with patch.dict(os.environ, {"BOVIS_CORS_ORIGINS": "https://app.example.com"}):
            settings = Settings()
        assert settings.cors_origin_list == ["https://app.example.com"]

    def test_multiple_origins(self) -> None:
        origins = "https://app.example.com,https://admin.example.com"
        with patch.dict(os.environ, {"BOVIS_CORS_ORIGINS": origins}):
            settings = Settings()
        assert settings.cors_origin_list == [
            "https://app.example.com",
            "https://admin.example.com",
        ]


class TestLimitValidation:
    """Pagination and login limits are validated."""

    def test_default_page_size_cannot_exceed_max(self) -> None:
        with pytest.raises(ValueError):
            Settings(max_page_size=10, default_page_size=20)

    def test_negative_max_page_size_rejected(self) -> None:
        with pytest.raises(ValueError):
            Settings(max_page_size=-1)

    def test_login_attempt_limit_bounds(self) -> None:
        with pytest.raises(ValueError):
            Settings(login_attempt_limit=0)


class TestResetProtection:
    """Schema reset is guarded by environment and explicit flag."""

    def test_reset_allowed_in_development_with_flag(self) -> None:
        settings = Settings(environment=Environment.DEVELOPMENT, allow_schema_reset=True)
        assert settings.allow_schema_reset

    def test_reset_disabled_without_flag(self) -> None:
        settings = Settings(environment=Environment.DEVELOPMENT)
        assert not settings.allow_schema_reset

    def test_load_settings_returns_validated_instance(self) -> None:
        settings = load_settings()
        assert isinstance(settings, Settings)
        assert settings.environment == Environment.DEVELOPMENT
