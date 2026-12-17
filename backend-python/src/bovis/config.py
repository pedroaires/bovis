"""Validated environment settings for the Bovis backend.

All runtime configuration is loaded from the environment. This module never
contains committed secrets.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache

from pydantic import Field, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    """Runtime environment names."""

    DEVELOPMENT = "development"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Application settings loaded from environment variables.

    Required secrets must be provided explicitly in production. Development
    defaults are supplied only for local convenience and must not be used in
    production.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="BOVIS_",
        extra="ignore",
    )

    environment: Environment = Field(
        default=Environment.DEVELOPMENT,
        description="Runtime environment.",
    )

    database_url: str = Field(
        default="postgresql+asyncpg://bovisuser:bovis1111@localhost:5432/bovisdb",
        description="Async PostgreSQL connection URL.",
    )

    secret_key: str = Field(
        default="development-secret-do-not-use-in-production",
        min_length=32,
        description="Signing secret for tokens and session material.",
    )

    access_token_expire_minutes: int = Field(
        default=15,
        ge=1,
        le=1440,
        description="Access token lifetime in minutes.",
    )

    refresh_token_expire_days: int = Field(
        default=7,
        ge=1,
        le=365,
        description="Refresh token lifetime in days.",
    )

    cors_origins: str = Field(
        default="http://localhost:3000",
        description="Allowed CORS origins as a comma-separated string.",
    )

    max_page_size: int = Field(
        default=100,
        ge=1,
        le=1000,
        description="Maximum page size for list endpoints.",
    )

    default_page_size: int = Field(
        default=20,
        ge=1,
        le=200,
        description="Default page size for list endpoints.",
    )

    login_attempt_limit: int = Field(
        default=5,
        ge=1,
        le=100,
        description="Failed login attempts before rate limiting.",
    )

    idempotency_ttl_seconds: int = Field(
        default=86400,
        ge=1,
        le=31536000,
        description="Lifetime of successful commercial command replay records.",
    )

    expose_openapi: bool = Field(
        default=True,
        description="Whether to expose interactive OpenAPI documentation.",
    )

    log_level: str = Field(
        default="INFO",
        pattern=r"^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$",
        description="Structured logging level.",
    )

    allow_schema_reset: bool = Field(
        default=False,
        description="Whether the guarded reset command may run.",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        """Return CORS origins as a list of stripped strings."""
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def is_production(self) -> bool:
        """Return True when running in production."""
        return self.environment == Environment.PRODUCTION

    @field_validator("secret_key", mode="after")
    @classmethod
    def _reject_default_secret_in_production(
        cls,
        value: str,
        info: ValidationInfo,
    ) -> str:
        environment = info.data.get("environment")
        if environment == Environment.PRODUCTION and "development" in value.lower():
            raise ValueError(
                "secret_key must be changed from the development default in production",
            )
        return value

    @field_validator("allow_schema_reset", mode="after")
    @classmethod
    def _block_reset_in_production(
        cls,
        value: bool,
        info: ValidationInfo,
    ) -> bool:
        environment = info.data.get("environment")
        if environment == Environment.PRODUCTION and value:
            raise ValueError("schema reset is not allowed in production")
        return value

    @field_validator("default_page_size", mode="after")
    @classmethod
    def _default_page_size_not_larger_than_max(
        cls,
        value: int,
        info: ValidationInfo,
    ) -> int:
        max_page = info.data.get("max_page_size")
        if max_page is not None and value > max_page:
            raise ValueError("default_page_size cannot exceed max_page_size")
        return value


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()


def load_settings() -> Settings:
    """Load and validate settings, raising on missing required values."""
    return Settings()


__all__ = [
    "Environment",
    "Settings",
    "get_settings",
    "load_settings",
]
