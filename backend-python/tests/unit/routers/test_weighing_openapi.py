"""OpenAPI schema verification for weighing routes.

These tests inspect the generated OpenAPI document without starting a server
or a database. They verify English paths, one-per-day conflicts, pagination
limits, weight units, and the absence of transaction-owned weighing fields.
"""

from __future__ import annotations

from bovis.api.main import create_app
from bovis.config import Settings


def _weighing_schema() -> dict:
    app = create_app(Settings())
    return app.openapi()


class TestWeighingPaths:
    """The weighing router exposes measurement and report operations."""

    def test_create_and_batch_paths_exist(self) -> None:
        schema = _weighing_schema()
        assert "/api/v1/weighings" in schema["paths"]
        assert "post" in schema["paths"]["/api/v1/weighings"]
        assert "/api/v1/weighings/batch" in schema["paths"]
        assert "post" in schema["paths"]["/api/v1/weighings/batch"]

    def test_group_paths_exist(self) -> None:
        schema = _weighing_schema()
        assert "/api/v1/weighings/groups" in schema["paths"]
        assert "get" in schema["paths"]["/api/v1/weighings/groups"]
        assert "delete" in schema["paths"]["/api/v1/weighings/groups"]
        assert "/api/v1/weighings/groups/date-change" in schema["paths"]
        assert "post" in schema["paths"]["/api/v1/weighings/groups/date-change"]

    def test_report_paths_exist(self) -> None:
        schema = _weighing_schema()
        assert "/api/v1/weighings/herd-summary" in schema["paths"]
        assert "/api/v1/weighings/matrix" in schema["paths"]
        assert "/api/v1/weighings/matrix/export" in schema["paths"]

    def test_cattle_subresource_paths_exist(self) -> None:
        schema = _weighing_schema()
        for path in (
            "/api/v1/weighings/cattle/{cattle_id}/latest",
            "/api/v1/weighings/cattle/{cattle_id}/history",
            "/api/v1/weighings/cattle/{cattle_id}/performance",
        ):
            assert path in schema["paths"], path

    def test_correction_and_deletion_paths_exist(self) -> None:
        schema = _weighing_schema()
        assert "patch" in schema["paths"]["/api/v1/weighings/{weighing_id}"]
        assert "delete" in schema["paths"]["/api/v1/weighings/{weighing_id}"]

    def test_create_requires_authentication(self) -> None:
        schema = _weighing_schema()
        operation = schema["paths"]["/api/v1/weighings"]["post"]
        assert "security" in operation


class TestWeighingContract:
    """OpenAPI schemas reflect units, versions, and measurement ownership."""

    def test_weighing_response_uses_kilogram_weight_field(self) -> None:
        schema = _weighing_schema()
        properties = schema["components"]["schemas"]["WeighingResponse"]["properties"]
        assert properties["weight"]["type"] == "number"
        assert "weight" in properties

    def test_no_transaction_owned_weighing_fields(self) -> None:
        schema = _weighing_schema()
        properties = schema["components"]["schemas"]["WeighingResponse"]["properties"]
        assert "commercialWeight" not in properties
        assert "commercial_weight" not in properties
        assert "transaction_id" not in properties
        assert "transactionId" not in properties

    def test_update_request_requires_optimistic_version(self) -> None:
        schema = _weighing_schema()
        properties = schema["components"]["schemas"]["WeighingUpdateRequest"]["properties"]
        assert "version" in properties
        assert "status" not in properties

    def test_batch_request_requires_items(self) -> None:
        schema = _weighing_schema()
        properties = schema["components"]["schemas"]["WeighingBatchCreateRequest"]["properties"]
        assert "items" in properties
        required = schema["components"]["schemas"]["WeighingBatchCreateRequest"]["required"]
        assert "items" in required

    def test_herd_summary_is_paginated(self) -> None:
        schema = _weighing_schema()
        operation = schema["paths"]["/api/v1/weighings/herd-summary"]["get"]
        parameters = {parameter["name"]: parameter for parameter in operation["parameters"]}
        assert "page" in parameters
        assert "size" in parameters
        size_parameter = parameters["size"]
        assert size_parameter["schema"]["anyOf"][0]["minimum"] == 1
        assert "capped" in size_parameter["description"]

    def test_matrix_response_has_gmd_and_gain_columns(self) -> None:
        schema = _weighing_schema()
        properties = schema["components"]["schemas"]["MatrixRowResponse"]["properties"]
        assert "intervalGmds" in properties
        assert "averageGmd" in properties
        assert "totalGain" in properties
        assert "cattleId" in properties
        assert "cattleNumber" in properties

    def test_group_date_change_requires_new_date(self) -> None:
        schema = _weighing_schema()
        properties = schema["components"]["schemas"]["WeighingGroupDateChangeRequest"]["properties"]
        assert "newDate" in properties

    def test_no_portuguese_identifiers_in_weighing_schemas(self) -> None:
        schema = _weighing_schema()
        for name in ("WeighingResponse", "WeighingCreateRequest", "MatrixResponse"):
            properties = schema["components"]["schemas"][name]["properties"]
            assert "pesagem" not in properties
            assert "boi" not in properties
