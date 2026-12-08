"""OpenAPI schema verification for breed and cattle routers.

These tests inspect the generated OpenAPI document without starting a server
or a database. They verify English paths, camelCase contract fields, security
declarations, and the cattle registry's permanent-identity and lifecycle model.
"""

from __future__ import annotations

from bovis.api.main import create_app
from bovis.config import Settings


def _cattle_schema() -> dict:
    app = create_app(Settings())
    return app.openapi()


class TestBreedPaths:
    """The breeds router exposes explicit catalog operations."""

    def test_breeds_list_and_create_paths_exist(self) -> None:
        schema = _cattle_schema()
        assert "/api/v1/breeds" in schema["paths"]
        assert "get" in schema["paths"]["/api/v1/breeds"]
        assert "post" in schema["paths"]["/api/v1/breeds"]

    def test_breed_detail_and_delete_paths_exist(self) -> None:
        schema = _cattle_schema()
        assert "/api/v1/breeds/{breed_id}" in schema["paths"]
        assert "get" in schema["paths"]["/api/v1/breeds/{breed_id}"]
        assert "delete" in schema["paths"]["/api/v1/breeds/{breed_id}"]

    def test_create_breed_requires_authentication(self) -> None:
        schema = _cattle_schema()
        operation = schema["paths"]["/api/v1/breeds"]["post"]
        assert "security" in operation


class TestCattlePaths:
    """The cattle router exposes the registry lifecycle operations."""

    def test_register_and_search_paths_exist(self) -> None:
        schema = _cattle_schema()
        assert "/api/v1/cattle" in schema["paths"]
        assert "post" in schema["paths"]["/api/v1/cattle"]
        assert "get" in schema["paths"]["/api/v1/cattle"]

    def test_detail_metadata_death_archive_history_paths_exist(self) -> None:
        schema = _cattle_schema()
        assert "get" in schema["paths"]["/api/v1/cattle/{cattle_id}"]
        assert "patch" in schema["paths"]["/api/v1/cattle/{cattle_id}/metadata"]
        assert "post" in schema["paths"]["/api/v1/cattle/{cattle_id}/death"]
        assert "post" in schema["paths"]["/api/v1/cattle/{cattle_id}/archive"]
        assert "get" in schema["paths"]["/api/v1/cattle/{cattle_id}/history"]

    def test_register_cattle_requires_authentication(self) -> None:
        schema = _cattle_schema()
        operation = schema["paths"]["/api/v1/cattle"]["post"]
        assert "security" in operation


class TestCattleContract:
    """OpenAPI schemas reflect permanent identity and reusable numbers."""

    def test_cattle_response_uses_camel_case_identity_fields(self) -> None:
        schema = _cattle_schema()
        properties = schema["components"]["schemas"]["CattleResponse"]["properties"]
        assert "cattleId" in properties
        assert "cattleNumber" in properties
        assert "breedId" in properties

    def test_cattle_response_reflects_origins_statuses_archival_versions(self) -> None:
        schema = _cattle_schema()
        properties = schema["components"]["schemas"]["CattleResponse"]["properties"]
        assert properties["origin"]["type"] == "string"
        assert properties["status"]["type"] == "string"
        assert "archivedAt" in properties
        assert properties["version"]["type"] == "integer"
        assert properties["registrationDate"]["type"] == "string"

    def test_cattle_register_request_has_expected_fields(self) -> None:
        schema = _cattle_schema()
        properties = schema["components"]["schemas"]["CattleRegisterRequest"]["properties"]
        assert "cattleNumber" in properties
        assert "breedId" in properties
        assert "registrationDate" in properties

    def test_metadata_update_requires_optimistic_version(self) -> None:
        schema = _cattle_schema()
        properties = schema["components"]["schemas"]["CattleMetadataUpdateRequest"]["properties"]
        assert "version" in properties
        required = schema["components"]["schemas"]["CattleMetadataUpdateRequest"]["required"]
        assert "version" in required
        assert "status" not in properties
        assert "origin" not in properties

    def test_death_request_requires_reason(self) -> None:
        schema = _cattle_schema()
        properties = schema["components"]["schemas"]["CattleDeathRequest"]["properties"]
        assert "effectiveDate" in properties
        assert "reason" in properties
        required = schema["components"]["schemas"]["CattleDeathRequest"]["required"]
        assert "reason" in required

    def test_status_event_response_records_transitions(self) -> None:
        schema = _cattle_schema()
        properties = schema["components"]["schemas"]["CattleStatusEventResponse"]["properties"]
        assert "previousStatus" in properties
        assert "newStatus" in properties
        assert "effectiveDate" in properties
        assert "cattleId" in properties

    def test_breed_response_fields(self) -> None:
        schema = _cattle_schema()
        properties = schema["components"]["schemas"]["BreedResponse"]["properties"]
        assert "id" in properties
        assert "name" in properties
        assert "displayName" in properties
        assert "version" in properties

    def test_search_filters_are_exposed(self) -> None:
        schema = _cattle_schema()
        operation = schema["paths"]["/api/v1/cattle"]["get"]
        parameters = {parameter["name"] for parameter in operation["parameters"]}
        assert "cattleNumber" in parameters
        assert "breedId" in parameters
        assert "status" in parameters
        assert "origin" in parameters
        assert "archived" in parameters

    def test_no_portuguese_identifiers_in_cattle_schemas(self) -> None:
        schema = _cattle_schema()
        for name in ("CattleResponse", "BreedResponse", "CattleRegisterRequest"):
            properties = schema["components"]["schemas"][name]["properties"]
            assert "raca" not in properties
            assert "boi" not in properties
