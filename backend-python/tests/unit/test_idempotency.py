"""Fingerprint compatibility shared by transaction and weighing commands."""

import hashlib
from datetime import date
from decimal import Decimal

import pytest

from bovis.application.idempotency import request_digest, validate_idempotency_key
from bovis.domain.errors import ValidationError


def test_digest_preserves_existing_json_bytes_for_transaction_payload() -> None:
    payload = {"weight": Decimal("300.00"), "date": date(2026, 1, 15), "name": "Boi é"}
    canonical = b'{"date":"2026-01-15","name":"Boi \\u00e9","weight":"300.00"}'
    assert request_digest(payload) == hashlib.sha256(canonical).hexdigest()
    assert request_digest(dict(reversed(list(payload.items())))) == request_digest(payload)


def test_batch_digest_preserves_item_order_and_value_representation() -> None:
    items = [{"cattle_id": 2, "weight": Decimal("300.00")}, {"cattle_id": 1, "weight": "200"}]
    canonical = b'[{"cattle_id":2,"weight":"300.00"},{"cattle_id":1,"weight":"200"}]'
    assert request_digest(items) == hashlib.sha256(canonical).hexdigest()
    assert request_digest(list(reversed(items))) != request_digest(items)
    assert request_digest({"weight": Decimal("300.0")}) != request_digest(
        {"weight": Decimal("300.00")}
    )


@pytest.mark.parametrize("key", ["", " ", "\n\t", "a" * 256])
def test_invalid_key_keeps_validation_error(key: str) -> None:
    with pytest.raises(ValidationError, match="idempotency key must contain 1 to 255 characters"):
        validate_idempotency_key(key)


@pytest.mark.parametrize("key", ["a", "a" * 255, " key ", "é" * 255])
def test_valid_key_is_not_normalized(key: str) -> None:
    assert validate_idempotency_key(key) is None
