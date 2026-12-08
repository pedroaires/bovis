"""OpenAPI schema verification for breed and cattle routers.

These tests inspect the generated OpenAPI document without starting a server
or a database. They verify camelCase contract fields and the cattle registry's
permanent-identity and lifecycle model.
"""

from __future__ import annotations

from bovis.api.main import create_app
from bovis.config import Settings


def _cattle_schema() -> dict:
    app = create_app(Settings())
    return app.openapi()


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
