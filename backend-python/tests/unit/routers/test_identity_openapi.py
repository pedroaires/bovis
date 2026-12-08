"""OpenAPI schema verification for identity routers.

These tests inspect the generated OpenAPI document without starting a server or
a database. They verify English fields and response models for the identity
and user-management API.
"""

from __future__ import annotations

from bovis.api.main import create_app
from bovis.config import Settings


def _identity_schema() -> dict:
    app = create_app(Settings())
    return app.openapi()


class TestIdentitySchemas:
    """Schemas use English field names and expected shapes."""

    def test_login_request_uses_english_email_and_password(self) -> None:
        schema = _identity_schema()
        properties = schema["components"]["schemas"]["LoginRequest"]["properties"]
        assert "email" in properties
        assert "password" in properties
        assert "senha" not in properties

    def test_user_response_uses_english_fields(self) -> None:
        schema = _identity_schema()
        properties = schema["components"]["schemas"]["UserResponse"]["properties"]
        assert "id" in properties
        assert "email" in properties
        assert "display_name" in properties
        assert "is_admin" in properties
        assert "active" in properties
        assert "version" in properties
        assert "password_hash" not in properties

    def test_create_user_request_uses_english_fields(self) -> None:
        schema = _identity_schema()
        properties = schema["components"]["schemas"]["CreateUserRequest"]["properties"]
        assert "email" in properties
        assert "display_name" in properties
        assert "password" in properties
        assert "is_admin" in properties
