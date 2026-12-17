"""Validate documented examples against real schemas without sending HTTP requests."""

import json
import re
from pathlib import Path

import pytest
from pydantic import BaseModel, TypeAdapter

from bovis.api.conventions import Page, ProblemResponse
from bovis.api.main import create_app
from bovis.api.schemas.cattle import (
    BreedCreateRequest,
    BreedResponse,
    CattleDeathRequest,
    CattleMetadataUpdateRequest,
    CattleRegisterRequest,
    CattleResponse,
    CattleStatusEventResponse,
)
from bovis.api.schemas.identity import (
    CreateUserRequest,
    LoginRequest,
    LoginResponse,
    LogoutRequest,
    RefreshRequest,
    TokenResponse,
    UpdateUserRequest,
    UserResponse,
)
from bovis.api.schemas.transaction import (
    PurchaseRequest,
    ReversalRequest,
    SaleRequest,
    TransactionMetadataRequest,
    TransactionPage,
    TransactionResponse,
)
from bovis.api.schemas.treatment import (
    MedicationCreateRequest,
    MedicationResponse,
    MedicationUpdateRequest,
    TreatmentCreateRequest,
    TreatmentDeleteRequest,
    TreatmentResponse,
    TreatmentUpdateRequest,
)
from bovis.api.schemas.weighing import (
    GroupedSummaryResponse,
    HerdSummaryItemResponse,
    MatrixDatesRequest,
    MatrixResponse,
    PerformanceResponse,
    WeighingBatchCreateRequest,
    WeighingCreateRequest,
    WeighingDeleteRequest,
    WeighingGroupDateChangeRequest,
    WeighingRecordDeleteRequest,
    WeighingResponse,
    WeighingUpdateRequest,
)

DOCUMENT = Path(__file__).resolve().parents[3] / "docs" / "api-usage.md"
MODELS = {
    "BreedCreateRequest": BreedCreateRequest,
    "BreedResponse": BreedResponse,
    "CattleDeathRequest": CattleDeathRequest,
    "CattleMetadataUpdateRequest": CattleMetadataUpdateRequest,
    "CattleRegisterRequest": CattleRegisterRequest,
    "CattleResponse": CattleResponse,
    "CattleStatusEventResponse": CattleStatusEventResponse,
    "CreateUserRequest": CreateUserRequest,
    "LoginRequest": LoginRequest,
    "LoginResponse": LoginResponse,
    "LogoutRequest": LogoutRequest,
    "RefreshRequest": RefreshRequest,
    "TokenResponse": TokenResponse,
    "UpdateUserRequest": UpdateUserRequest,
    "UserResponse": UserResponse,
    "MedicationCreateRequest": MedicationCreateRequest,
    "MedicationResponse": MedicationResponse,
    "MedicationUpdateRequest": MedicationUpdateRequest,
    "TreatmentCreateRequest": TreatmentCreateRequest,
    "TreatmentDeleteRequest": TreatmentDeleteRequest,
    "TreatmentResponse": TreatmentResponse,
    "TreatmentUpdateRequest": TreatmentUpdateRequest,
    "PurchaseRequest": PurchaseRequest,
    "ReversalRequest": ReversalRequest,
    "SaleRequest": SaleRequest,
    "TransactionMetadataRequest": TransactionMetadataRequest,
    "TransactionPage": TransactionPage,
    "TransactionResponse": TransactionResponse,
    "GroupedSummaryResponse": GroupedSummaryResponse,
    "HerdSummaryItemResponse": HerdSummaryItemResponse,
    "MatrixDatesRequest": MatrixDatesRequest,
    "MatrixResponse": MatrixResponse,
    "PerformanceResponse": PerformanceResponse,
    "WeighingBatchCreateRequest": WeighingBatchCreateRequest,
    "WeighingCreateRequest": WeighingCreateRequest,
    "WeighingDeleteRequest": WeighingDeleteRequest,
    "WeighingGroupDateChangeRequest": WeighingGroupDateChangeRequest,
    "WeighingRecordDeleteRequest": WeighingRecordDeleteRequest,
    "WeighingResponse": WeighingResponse,
    "WeighingUpdateRequest": WeighingUpdateRequest,
    "Page": Page,
    "ProblemResponse": ProblemResponse,
}
OPERATION = re.compile(r"<!-- operation: (GET|POST|PATCH|DELETE) (\S+) -->")
EXAMPLE = re.compile(r"<!-- validate: (\S+?) -->\s*```json\n(.*?)```", re.S)


class HealthStatus(BaseModel):
    status: str


def examples() -> list[tuple[str, object]]:
    return [
        (name, json.loads(body))
        for name, body in EXAMPLE.findall(DOCUMENT.read_text(encoding="utf-8"))
    ]


def resolve(name: str):
    if name == "HealthStatus":
        return HealthStatus
    if name.startswith("list[") and name.endswith("]"):
        return TypeAdapter(list[MODELS[name[5:-1]]])
    if name.startswith("Page[") and name.endswith("]"):
        return Page[MODELS[name[5:-1]]]
    return MODELS[name]


def test_every_documented_operation_exists_in_the_contract():
    text = DOCUMENT.read_text(encoding="utf-8")
    documented = {(method, path) for method, path in OPERATION.findall(text)}
    contract = {
        (method.upper(), path)
        for path, operations in create_app().openapi()["paths"].items()
        for method in operations
    }
    assert documented == contract
    assert len(documented) == len(contract)


@pytest.mark.parametrize(("name", "payload"), examples())
def test_examples_validate_against_generated_schemas(name: str, payload: object) -> None:
    model = resolve(name)
    if isinstance(model, TypeAdapter):
        model.validate_python(payload)
    else:
        model.model_validate(payload)
