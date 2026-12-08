"""OpenAPI schema verification for identity routers.

These tests inspect the generated OpenAPI document without starting a server or
a database. They verify paths, English fields, security declarations, and
response models for the identity and user-management API.
"""

from __future__ import annotations

from bovis.api.main import create_app
from bovis.config import Settings


def _identity_schema() -> dict:
    app = create_app(Settings())
    return app.openapi()


class TestAuthPaths:
    """The auth router exposes the expected English paths and operations."""

    def test_login_path_exists(self) -> None:
        schema = _identity_schema()
        assert "/api/v1/auth/login" in schema["paths"]
        assert "post" in schema["paths"]["/api/v1/auth/login"]

    def test_refresh_path_exists(self) -> None:
        schema = _identity_schema()
        assert "/api/v1/auth/refresh" in schema["paths"]
        assert "post" in schema["paths"]["/api/v1/auth/refresh"]

    def test_logout_path_exists(self) -> None:
        schema = _identity_schema()
        assert "/api/v1/auth/logout" in schema["paths"]
        assert "post" in schema["paths"]["/api/v1/auth/logout"]

    def test_me_path_exists(self) -> None:
        schema = _identity_schema()
        assert "/api/v1/auth/me" in schema["paths"]
        assert "get" in schema["paths"]["/api/v1/auth/me"]


class TestUsersPaths:
    """The users router exposes the expected administrator paths."""

    def test_users_list_and_create_paths_exist(self) -> None:
        schema = _identity_schema()
        assert "/api/v1/users" in schema["paths"]
        assert "get" in schema["paths"]["/api/v1/users"]
        assert "post" in schema["paths"]["/api/v1/users"]

    def test_user_update_path_exists(self) -> None:
        schema = _identity_schema()
        assert "/api/v1/users/{user_id}" in schema["paths"]
        assert "patch" in schema["paths"]["/api/v1/users/{user_id}"]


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


class TestIdentitySecurity:
    """Protected endpoints declare bearer-token security."""

    def test_me_requires_bearer_auth(self) -> None:
        schema = _identity_schema()
        operation = schema["paths"]["/api/v1/auth/me"]["get"]
        assert operation.get("security") == [{"HTTPBearer": []}]

    def test_users_endpoints_require_bearer_auth(self) -> None:
        schema = _identity_schema()
        list_op = schema["paths"]["/api/v1/users"]["get"]
        create_op = schema["paths"]["/api/v1/users"]["post"]
        update_op = schema["paths"]["/api/v1/users/{user_id}"]["patch"]
        assert list_op.get("security") == [{"HTTPBearer": []}]
        assert create_op.get("security") == [{"HTTPBearer": []}]
        assert update_op.get("security") == [{"HTTPBearer": []}]

    def test_login_has_no_security(self) -> None:
        schema = _identity_schema()
        operation = schema["paths"]["/api/v1/auth/login"]["post"]
        assert operation.get("security") is None

    def test_security_scheme_is_http_bearer(self) -> None:
        schema = _identity_schema()
        security_schemes = schema["components"]["securitySchemes"]
        assert "HTTPBearer" in security_schemes
        assert security_schemes["HTTPBearer"]["type"] == "http"
        assert security_schemes["HTTPBearer"]["scheme"] == "bearer"
