"""Tests for the FastAPI application factory."""

from bovis.api.main import create_app
from bovis.config import Settings


def test_app_imports_and_opens_api_generation() -> None:
    """The factory creates an app and generates an English OpenAPI document."""
    settings = Settings()
    app = create_app(settings)

    schema = app.openapi()
    assert schema["info"]["title"] == "Bovis API"


def test_openapi_is_disabled_in_production() -> None:
    """Production settings suppress interactive OpenAPI documentation."""
    settings = Settings(
        environment="production",
        secret_key="a-production-secret-that-is-long-enough-for-use",
        expose_openapi=False,
    )
    app = create_app(settings)

    assert app.openapi_url is None
    assert app.docs_url is None
    assert app.redoc_url is None


def test_cors_middleware_is_registered() -> None:
    """CORS middleware is installed from configured origins."""
    settings = Settings(cors_origins="https://app.example.com, https://admin.example.com")
    app = create_app(settings)

    cors = [m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware"]
    assert len(cors) == 1
    assert cors[0].kwargs["allow_origins"] == [
        "https://app.example.com",
        "https://admin.example.com",
    ]
