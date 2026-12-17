"""Reviewed OpenAPI contract: capability coverage, conventions, and no legacy paths."""

import json
import re
from pathlib import Path

from bovis.api.main import create_app

DOCUMENT = Path(__file__).resolve().parents[3] / "docs" / "openapi.json"

REQUIRED_PATHS = {
    "identity": {
        "/api/v1/auth/login": {"post"},
        "/api/v1/auth/refresh": {"post"},
        "/api/v1/auth/logout": {"post"},
        "/api/v1/auth/me": {"get"},
        "/api/v1/users": {"get", "post"},
        "/api/v1/users/{user_id}": {"patch"},
    },
    "cattle": {
        "/api/v1/breeds": {"get", "post"},
        "/api/v1/breeds/{breed_id}": {"get", "delete"},
        "/api/v1/cattle": {"get", "post"},
        "/api/v1/cattle/{cattle_id}": {"get"},
        "/api/v1/cattle/{cattle_id}/metadata": {"patch"},
        "/api/v1/cattle/{cattle_id}/death": {"post"},
        "/api/v1/cattle/{cattle_id}/archive": {"post"},
        "/api/v1/cattle/{cattle_id}/history": {"get"},
    },
    "weighing": {
        "/api/v1/weighings": {"post"},
        "/api/v1/weighings/batch": {"post"},
        "/api/v1/weighings/{weighing_id}": {"patch", "delete"},
        "/api/v1/weighings/groups": {"get", "delete"},
        "/api/v1/weighings/groups/{group_date}/weighings": {"get"},
        "/api/v1/weighings/groups/date-change": {"post"},
        "/api/v1/weighings/matrix": {"get"},
        "/api/v1/weighings/matrix/export": {"post"},
        "/api/v1/weighings/herd-summary": {"get"},
        "/api/v1/weighings/cattle/{cattle_id}/history": {"get"},
        "/api/v1/weighings/cattle/{cattle_id}/latest": {"get"},
        "/api/v1/weighings/cattle/{cattle_id}/performance": {"get"},
    },
    "treatment": {
        "/api/v1/medications": {"get", "post"},
        "/api/v1/medications/{medication_id}": {"get", "patch"},
        "/api/v1/treatments": {"post"},
        "/api/v1/treatments/{treatment_id}": {"patch", "delete"},
        "/api/v1/treatments/cattle/{cattle_id}/history": {"get"},
    },
    "commerce": {
        "/api/v1/transactions": {"get"},
        "/api/v1/transactions/{transaction_id}": {"get"},
        "/api/v1/transactions/purchases": {"post"},
        "/api/v1/transactions/sales": {"post"},
        "/api/v1/transactions/{transaction_id}/metadata": {"patch"},
        "/api/v1/transactions/{transaction_id}/reversals": {"post"},
    },
    "runtime": {"/health/live": {"get"}, "/health/ready": {"get"}},
}
PUBLIC = {"/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/logout"}
IDEMPOTENT = {
    "/api/v1/transactions/purchases",
    "/api/v1/transactions/sales",
    "/api/v1/transactions/{transaction_id}/reversals",
    "/api/v1/weighings/batch",
}
LEGACY = re.compile(
    r"(?i)\b(boi|bois|lote|lotes|raca|racas|pesagem|pesagens|medicacao|medicacoes|"
    r"tratamento|tratamentos|compra|compras|venda|vendas|cadastra|edita|deleta|"
    r"java|spring|springfox|legacy|compat)\b"
)


def document() -> dict:
    return create_app().openapi()


def test_committed_contract_matches_the_application():
    assert json.loads(DOCUMENT.read_text(encoding="utf-8")) == document()
    assert document()["info"]["version"] == "0.1.0"


def test_every_capability_exposes_its_expected_operations():
    paths = document()["paths"]
    for capability, expected in REQUIRED_PATHS.items():
        assert expected.keys() <= paths.keys(), capability
        for path, methods in expected.items():
            assert set(paths[path]) == methods, (capability, path)


def test_contract_has_no_legacy_or_portuguese_compatibility():
    doc = document()
    for path, operations in doc["paths"].items():
        assert not LEGACY.search(path), path
        for operation in operations.values():
            assert not LEGACY.search(json.dumps(operation)), path
            assert not any(term in path for term in ("draft", "cancel", "delete-all"))


def test_operations_are_documented_protected_and_use_problem_details():
    doc = document()
    for path, operations in doc["paths"].items():
        for method, operation in operations.items():
            assert operation.get("summary") or operation.get("description"), (path, method)
            assert operation.get("tags"), (path, method)
            if path.startswith("/api/v1") and path not in PUBLIC:
                assert operation.get("security") == [{"HTTPBearer": []}], (path, method)
            else:
                assert not operation.get("security"), (path, method)
            for status, response in operation["responses"].items():
                if int(status) >= 400:
                    assert response["content"] == {
                        "application/problem+json": {
                            "schema": {"$ref": "#/components/schemas/ProblemResponse"}
                        }
                    }, (path, method, status)


def test_security_scheme_is_http_bearer():
    scheme = document()["components"]["securitySchemes"]["HTTPBearer"]
    assert scheme["type"] == "http"
    assert scheme["scheme"] == "bearer"


def test_transport_conventions_are_visible_in_the_contract():
    doc = document()
    for path in IDEMPOTENT:
        parameters = doc["paths"][path]["post"]["parameters"]
        header = next(p for p in parameters if p["name"] == "Idempotency-Key")
        assert header["required"] and header["schema"]["maxLength"] == 255
    for path in (
        "/api/v1/cattle/{cattle_id}/metadata",
        "/api/v1/transactions/{transaction_id}/metadata",
    ):
        schemas = doc["paths"][path]["patch"]["requestBody"]["content"]["application/json"][
            "schema"
        ]
        model = doc["components"]["schemas"][schemas["$ref"].split("/")[-1]]
        assert model["properties"]["version"]["exclusiveMinimum"] == 0
    assert "409" in doc["paths"]["/api/v1/transactions/purchases"]["post"]["responses"]
