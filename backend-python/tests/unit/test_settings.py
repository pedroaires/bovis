"""Unit tests for validated environment settings."""

import os

import pytest

from bovis.config import Environment, Settings, load_settings


@pytest.fixture(autouse=True)
def isolated_settings_environment(monkeypatch, tmp_path):
    """Exercise explicit inputs/defaults, never the developer's environment or .env."""
    for name in os.environ:
        if name.startswith("BOVIS_"):
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)


class TestSettingsDefaults:
    """Default development settings load without extra configuration."""

    def test_development_defaults(self) -> None:
        settings = Settings()
        assert settings.environment == Environment.DEVELOPMENT
        assert not settings.is_production
        assert "asyncpg" in settings.database_url
        assert settings.cors_origin_list == ["http://localhost:3000"]
        assert settings.default_page_size <= settings.max_page_size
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

    @pytest.mark.parametrize(
        "origins, expected",
        [
            ("https://app.example.com", ["https://app.example.com"]),
            (
                " https://app.example.com, ,https://admin.example.com, ",
                ["https://app.example.com", "https://admin.example.com"],
            ),
            (" , ", []),
        ],
    )
    def test_environment_origins_are_stripped_and_empty_entries_ignored(
        self, monkeypatch, origins, expected
    ) -> None:
        monkeypatch.setenv("BOVIS_CORS_ORIGINS", origins)
        assert Settings().cors_origin_list == expected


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

    def test_load_settings_returns_validated_instance(self) -> None:
        settings = load_settings()
        assert isinstance(settings, Settings)
        assert settings.environment == Environment.DEVELOPMENT
