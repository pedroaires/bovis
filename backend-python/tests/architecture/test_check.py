"""Tests for the static architecture check.

These tests verify that ``check_architecture.py`` correctly rejects forbidden
imports from the domain and application packages while allowing the same
imports in infrastructure and API packages.
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.check_architecture import check_package  # noqa: E402

FIXTURES = Path(__file__).with_name("fixtures")


def test_domain_importing_fastapi_is_reported() -> None:
    reports = check_package(FIXTURES)
    assert any("domain/imports_fastapi.py" in line and "fastapi" in line for line in reports)


def test_domain_importing_sqlalchemy_is_reported() -> None:
    reports = check_package(FIXTURES)
    assert any("domain/imports_sqlalchemy.py" in line and "sqlalchemy" in line for line in reports)


def test_application_importing_fastapi_is_reported() -> None:
    reports = check_package(FIXTURES)
    assert any("application/imports_fastapi.py" in line and "fastapi" in line for line in reports)


def test_infrastructure_and_api_imports_are_allowed() -> None:
    """No fixture in the allowed packages should produce violations."""
    reports = check_package(FIXTURES)
    assert not any("infrastructure/" in line for line in reports)
    assert not any("api/" in line for line in reports)
