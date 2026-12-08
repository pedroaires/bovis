"""OpenAPI schema verification for medication and treatment routes.

These tests inspect the generated OpenAPI document without starting a server
or a database. They verify English paths, existing medication IDs, item
structure, effective-date errors, versions, deletion reason, and history
ordering declarations.
"""

from __future__ import annotations

from bovis.api.main import create_app
from bovis.config import Settings


def _treatment_schema() -> dict:
    app = create_app(Settings())
    return app.openapi()


class TestTreatmentPaths:
    """The medication and treatment routers expose catalog and record operations."""

    def test_medication_paths_exist(self) -> None:
        schema = _treatment_schema()
        assert "/api/v1/medications" in schema["paths"]
        assert "post" in schema["paths"]["/api/v1/medications"]
        assert "get" in schema["paths"]["/api/v1/medications"]
        assert "/api/v1/medications/{medication_id}" in schema["paths"]
        medication_path = schema["paths"]["/api/v1/medications/{medication_id}"]
        assert "get" in medication_path
        assert "patch" in medication_path

    def test_treatment_command_paths_exist(self) -> None:
        schema = _treatment_schema()
        assert "/api/v1/treatments" in schema["paths"]
        assert "post" in schema["paths"]["/api/v1/treatments"]
        assert "/api/v1/treatments/{treatment_id}" in schema["paths"]
        treatment_path = schema["paths"]["/api/v1/treatments/{treatment_id}"]
        assert "patch" in treatment_path
        assert "delete" in treatment_path

    def test_history_path_exists(self) -> None:
        schema = _treatment_schema()
        path = "/api/v1/treatments/cattle/{cattle_id}/history"
        assert path in schema["paths"]
        assert "get" in schema["paths"][path]

    def test_commands_require_authentication(self) -> None:
        schema = _treatment_schema()
        operation = schema["paths"]["/api/v1/treatments"]["post"]
        assert "security" in operation
        medication_operation = schema["paths"]["/api/v1/medications"]["post"]
        assert "security" in medication_operation


class TestTreatmentContract:
    """OpenAPI schemas reflect item structure, versions, and deletion reason."""

    def test_create_request_exposes_items_and_documents_missing_items_error(self) -> None:
        schema = _treatment_schema()
        properties = schema["components"]["schemas"]["TreatmentCreateRequest"]["properties"]
        assert "items" in properties
        assert "400" in schema["paths"]["/api/v1/treatments"]["post"]["responses"]

    def test_items_reference_existing_medications(self) -> None:
        schema = _treatment_schema()
        properties = schema["components"]["schemas"]["TreatmentItemRequest"]["properties"]
        assert "medicationId" in properties
        assert "dosage" in properties
        assert "unit" in properties

    def test_response_carries_items_and_version(self) -> None:
        schema = _treatment_schema()
        properties = schema["components"]["schemas"]["TreatmentResponse"]["properties"]
        assert "items" in properties
        assert "version" in properties
        assert "administrationDate" in properties
        item_properties = schema["components"]["schemas"]["TreatmentItemResponse"]["properties"]
        assert "medicationId" in item_properties
        assert "dosage" in item_properties
        assert "unit" in item_properties

    def test_medication_response_has_active_flag(self) -> None:
        schema = _treatment_schema()
        properties = schema["components"]["schemas"]["MedicationResponse"]["properties"]
        assert "active" in properties
        assert "name" in properties
        assert "displayName" in properties

    def test_deletion_requires_reason(self) -> None:
        schema = _treatment_schema()
        properties = schema["components"]["schemas"]["TreatmentDeleteRequest"]["properties"]
        assert "reason" in properties
        required = schema["components"]["schemas"]["TreatmentDeleteRequest"]["required"]
        assert "reason" in required

    def test_update_request_requires_optimistic_version(self) -> None:
        schema = _treatment_schema()
        properties = schema["components"]["schemas"]["TreatmentUpdateRequest"]["properties"]
        assert "version" in properties

    def test_effective_date_errors_are_documented(self) -> None:
        schema = _treatment_schema()
        operation = schema["paths"]["/api/v1/treatments"]["post"]
        responses = operation["responses"]
        assert "400" in responses
        assert "409" in responses

    def test_no_portuguese_identifiers_in_treatment_schemas(self) -> None:
        schema = _treatment_schema()
        for name in ("TreatmentResponse", "TreatmentCreateRequest", "MedicationResponse"):
            properties = schema["components"]["schemas"][name]["properties"]
            assert "medicacao" not in properties
            assert "tratamento" not in properties
            assert "boi" not in properties

    def test_every_medication_and_treatment_operation_requires_authentication(self) -> None:
        schema = _treatment_schema()
        for path, operations in schema["paths"].items():
            if path.startswith(("/api/v1/medications", "/api/v1/treatments")):
                for method, operation in operations.items():
                    if method in {"get", "post", "patch", "delete"}:
                        assert operation["security"], (method, path)

    def test_history_response_has_pagination_and_ordering_contract(self) -> None:
        schema = _treatment_schema()
        operation = schema["paths"]["/api/v1/treatments/cattle/{cattle_id}/history"]["get"]
        names = {parameter["name"] for parameter in operation["parameters"]}
        assert {"page", "size"} <= names
        assert "DESC" in operation["description"]
        properties = schema["components"]["schemas"]["TreatmentHistoryResponse"]["properties"]
        assert {"items", "total", "page", "size"} <= properties.keys()

    def test_treatment_sessions_finish_before_response_delivery(self) -> None:
        from bovis.api.dependencies import get_uow

        app = create_app(Settings())

        def walk(dependency):
            yield dependency
            for child in dependency.dependencies:
                yield from walk(child)

        for route in app.routes:
            if getattr(route, "path", "").startswith(("/api/v1/treatments", "/api/v1/medications")):
                sessions = [node for node in walk(route.dependant) if node.call is get_uow]
                assert any(node.scope == "function" for node in sessions)
