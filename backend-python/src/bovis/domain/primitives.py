"""Shared domain primitives."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .clock import FixedClock
from .errors import ValidationError


def normalize_name(value: str) -> str:
    """Normalize a free-text name for stable comparison.

    Lowercases the input, strips leading/trailing whitespace, and collapses
    any internal whitespace (including tabs) to a single space.

    Args:
        value: Raw name value.

    Returns:
        Normalized name.

    Raises:
        ValidationError: When normalization produces an empty string.
    """
    normalized = re.sub(r"\s+", " ", value.strip().lower())
    if not normalized:
        raise ValidationError("name cannot be empty")
    return normalized


def quantize(value: Decimal) -> Decimal:
    """Quantize a decimal to two places using ROUND_HALF_UP.

    Args:
        value: Decimal value to quantize.

    Returns:
        Quantized decimal with two decimal places.

    Raises:
        ValidationError: When the value is negative.
    """
    if value < 0:
        raise ValidationError("value cannot be negative")
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def quantize_signed(value: Decimal) -> Decimal:
    """Quantize a signed decimal to two places using ROUND_HALF_UP.

    Unlike :func:`quantize`, negative results are allowed because signed
    quantities such as daily weight gain can legitimately be negative.
    """
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class BusinessDate:
    """A calendar date that cannot be in the future."""

    value: date
    clock: FixedClock

    def __post_init__(self) -> None:
        """Validate the date is not in the future."""
        if self.value > self.clock.current_date():
            raise ValidationError("date cannot be in the future")
