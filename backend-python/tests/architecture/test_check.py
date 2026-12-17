"""Tests for the static architecture check.

These tests verify that ``check_architecture.py`` correctly rejects forbidden
imports from the domain and application packages while allowing the same
imports in infrastructure and API packages.
"""

import sys
from pathlib import Path

import pytest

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


@pytest.mark.parametrize(
    "statement",
    [
        "from sqlalchemy import select",
        "import asyncpg",
        "from bovis.infrastructure.database.models import Cattle",
        "from bovis.api.schemas.cattle import CattleResponse",
        "from ..infrastructure.database.models import Cattle",
        "from .. import infrastructure",
        "from bovis import api",
    ],
)
def test_application_cannot_bypass_domain_repository_boundary(tmp_path, statement):
    application = tmp_path / "application"
    application.mkdir()
    (application / "example.py").write_text(statement)
    assert len(check_package(tmp_path)) == 1


@pytest.mark.parametrize(
    "statement",
    [
        "from bovis.application.ports import CattleRepository",
        "from bovis.infrastructure.database.models import Cattle",
        "from bovis.api.schemas.cattle import CattleResponse",
    ],
)
def test_domain_cannot_depend_on_outer_layers(tmp_path, statement):
    domain = tmp_path / "domain"
    domain.mkdir()
    (domain / "example.py").write_text(statement)
    assert len(check_package(tmp_path)) == 1


def test_documented_src_directory_is_scanned(tmp_path):
    application = tmp_path / "bovis" / "application"
    application.mkdir(parents=True)
    (application / "example.py").write_text("from sqlalchemy import select")
    assert len(check_package(tmp_path)) == 1
