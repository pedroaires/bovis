import json

import pytest

from bovis.api.main import create_app
from bovis.api.schemas.transaction import PurchaseRequest, TransactionMetadataRequest
from bovis.domain.errors import DomainError


def test_commercial_routes_are_protected_and_require_idempotency_keys():
    paths = create_app().openapi()["paths"]
    for path, method in (
        ("/api/v1/transactions/purchases", "post"),
        ("/api/v1/transactions/sales", "post"),
        ("/api/v1/transactions/{transaction_id}/reversals", "post"),
    ):
        operation = paths[path][method]
        assert operation["security"]
        assert any(
            p["name"] == "Idempotency-Key" and p["required"] for p in operation["parameters"]
        )
        assert {"201", "400", "409"}.issubset(operation["responses"])
    assert "get" in paths["/api/v1/transactions"]
    assert "get" in paths["/api/v1/transactions/{transaction_id}"]
    assert "patch" in paths["/api/v1/transactions/{transaction_id}/metadata"]
    for path, operations in paths.items():
        if path.startswith("/api/v1/transactions"):
            assert "delete" not in operations
            assert not any(word in path for word in ("draft", "cancel", "weighing"))


def test_posted_schemas_have_no_client_calculated_fields_or_weighing_links():
    schemas = create_app().openapi()["components"]["schemas"]
    for name in ("PurchaseRequest", "SaleRequest", "PurchaseItemRequest", "SaleItemRequest"):
        fields = schemas[name]["properties"]
        assert not {"total", "subtotal", "itemValue", "weighingId"}.intersection(fields)
    assert schemas["TransactionState"]["enum"] == ["POSTED", "REVERSED"]
    assert schemas["TransactionOperation"]["enum"] == ["PURCHASE", "SALE"]
    for name in ("PurchaseRequest", "ReversalRequest"):
        assert schemas[name]["properties"]["confirm_duplicate_numbers"]["default"] is False
    assert set(schemas["DuplicateNumberDetail"]["properties"]) == {
        "cattle_number",
        "cattle_ids",
        "item_indexes",
    }
    assert "weighing" not in json.dumps(schemas["TransactionItemResponse"]).lower()


def test_calculated_fields_are_ignored_and_metadata_structure_conflicts():
    request = PurchaseRequest.model_validate(
        {
            "transactionDate": "2026-12-01",
            "pricingModel": "BY_HEAD",
            "counterparty": "Farm",
            "total": "1",
            "subtotal": "1",
            "items": [{"cattleNumber": "A1", "breedId": 1, "unitPrice": "100", "itemValue": "1"}],
        }
    )
    assert "total" not in request.model_dump() and "item_value" not in request.items[0].model_dump()
    assert request.items[0].commercial_weight is None
    for field in ("items", "operation", "transactionDate", "total", "state"):
        with pytest.raises(DomainError) as error:
            TransactionMetadataRequest.model_validate({"version": 1, field: "changed"})
        assert error.value.code == "TRANSACTION_CONFLICT"


def test_lists_are_paginated_with_typed_filters():
    operation = create_app().openapi()["paths"]["/api/v1/transactions"]["get"]
    assert {p["name"] for p in operation["parameters"]} >= {"page", "size", "operation", "state"}
