"""Contract inspection and pure exception checks; never HTTP integration tests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from bovis.api.main import create_app
from bovis.api.problem_details import exception_to_problem
from bovis.api.schemas.identity import UpdateUserRequest
from bovis.api.schemas.treatment import MedicationUpdateRequest
from bovis.application.context import CommandContext
from bovis.application.identity import UpdateUser
from bovis.application.treatment import UpdateMedication
from bovis.domain.cattle import CattleNumberConflictError, StaleVersionError

PAGED_PATHS = (
    "/api/v1/users",
    "/api/v1/breeds",
    "/api/v1/medications",
    "/api/v1/cattle",
    "/api/v1/cattle/{cattle_id}/history",
    "/api/v1/weighings/groups",
    "/api/v1/weighings/herd-summary",
    "/api/v1/weighings/cattle/{cattle_id}/history",
    "/api/v1/treatments/cattle/{cattle_id}/history",
    "/api/v1/transactions",
)


def test_all_applicable_lists_use_one_pagination_contract():
    doc = create_app().openapi()
    for path in PAGED_PATHS:
        operation = doc["paths"][path]["get"]
        params = {p["name"]: p for p in operation["parameters"]}
        assert {"page", "size"} <= params.keys(), path
        assert params["page"]["schema"]["minimum"] == 1
        assert params["size"]["schema"]["anyOf"][0]["minimum"] == 1
        schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        model = doc["components"]["schemas"][schema["$ref"].split("/")[-1]]
        assert set(model["properties"]) == {"items", "total", "page", "size"}, path


def test_business_endpoints_are_protected_and_errors_have_one_shape():
    doc = create_app().openapi()
    for path, operations in doc["paths"].items():
        for operation in operations.values():
            if path.startswith("/api/v1") and path not in {
                "/api/v1/auth/login",
                "/api/v1/auth/refresh",
                "/api/v1/auth/logout",
            }:
                assert operation.get("security"), path
            for status, response in operation["responses"].items():
                if int(status) >= 400:
                    assert response["content"] == {
                        "application/problem+json": {
                            "schema": {"$ref": "#/components/schemas/ProblemResponse"}
                        }
                    }
    for path in (
        "/api/v1/transactions/purchases",
        "/api/v1/transactions/sales",
        "/api/v1/transactions/{transaction_id}/reversals",
        "/api/v1/weighings/batch",
    ):
        params = doc["paths"][path]["post"]["parameters"]
        key = next(p for p in params if p["name"] == "Idempotency-Key")
        assert key["required"] and key["schema"]["maxLength"] == 255


def test_transport_errors_preserve_request_ids_without_credential_input():
    error = RequestValidationError(
        [
            {
                "loc": ("body", "password"),
                "msg": "Field required",
                "type": "missing",
                "input": "do-not-expose",
            }
        ]
    )
    problem = exception_to_problem(error, request_id="request-1", instance="/api/v1/auth/login")
    assert problem.status == 422
    assert problem.request_id == "request-1"
    assert "do-not-expose" not in str(problem.model_dump(by_alias=True))
    mapped = exception_to_problem(CattleNumberConflictError("conflict"), request_id="r")
    assert mapped.request_id == "r"


@pytest.mark.parametrize("model", [UpdateUserRequest, MedicationUpdateRequest])
def test_metadata_corrections_require_positive_versions(model):
    with pytest.raises(ValidationError):
        model.model_validate({})
    with pytest.raises(ValidationError):
        model.model_validate({"version": 0})


async def test_stale_user_metadata_is_rejected_before_mutation():
    users = AsyncMock()
    admin = SimpleNamespace(id=1, is_admin=True, active=True)
    user = SimpleNamespace(id=2, version=4)
    users.get.side_effect = [admin, user]
    with pytest.raises(StaleVersionError):
        await UpdateUser(users)(CommandContext(1, "r"), user_id=2, version=3, active=False)


async def test_stale_medication_metadata_is_rejected_before_audit():
    medications, audit = AsyncMock(), AsyncMock()
    medications.get.return_value = SimpleNamespace(version=4)
    with pytest.raises(StaleVersionError):
        await UpdateMedication(medications, AsyncMock(), audit)(
            CommandContext(1, "r"), medication_id=1, version=3, active=False
        )
    audit.append.assert_not_called()
