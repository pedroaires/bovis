from types import SimpleNamespace

from bovis.api.main import create_app
from bovis.api.problem_details import problem_response
from bovis.api.schemas.cattle import CattleRegisterRequest
from bovis.domain.cattle_numbers import DuplicateNumberConfirmationRequiredError, confirm_duplicates


def test_duplicate_policy_detects_batch_and_multiple_existing_matches():
    details = confirm_duplicates(["A1", "A1"], {"A1": [3, 1]}, confirmed=True)
    assert details == [{"cattle_number": "A1", "cattle_ids": [1, 3], "item_indexes": [0, 1]}]
    assert confirm_duplicates(["A1"], {}, confirmed=False) == []


def test_confirmation_is_explicit_in_openapi_and_error_contract():
    schema = create_app().openapi()["components"]["schemas"]["CattleRegisterRequest"]
    assert schema["properties"]["confirm_duplicate_numbers"]["default"] is False
    details = [{"cattle_number": "A1", "cattle_ids": [1, 2], "item_indexes": [0]}]
    response = problem_response(
        SimpleNamespace(
            url=SimpleNamespace(path="/api/v1/cattle"), state=SimpleNamespace(request_id="req")
        ),
        DuplicateNumberConfirmationRequiredError(details),
    )
    import json

    assert response.status_code == 409
    assert json.loads(response.body)["errors"] == details
    assert (
        CattleRegisterRequest(
            cattleNumber="A1",
            breedId=1,
            registrationDate="2026-12-01",
        ).confirm_duplicate_numbers
        is False
    )
