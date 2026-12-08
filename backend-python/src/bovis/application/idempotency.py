"""Shared request fingerprinting; feature handlers retain replay ownership."""

import hashlib
import json
from typing import Any

from bovis.domain.errors import ValidationError


def validate_idempotency_key(key: str) -> None:
    """Validate without stripping or changing the caller's stored key."""
    if not key.strip() or len(key) > 255:
        raise ValidationError("idempotency key must contain 1 to 255 characters")


def request_digest(payload: Any) -> str:
    """Hash the existing canonical JSON form without normalizing the payload."""
    return hashlib.sha256(
        json.dumps(payload, default=str, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
