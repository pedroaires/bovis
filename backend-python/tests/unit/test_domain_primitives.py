"""Failing unit tests for shared domain primitives.

These tests define the expected behavior of value objects and policies before
they are implemented.
"""

from datetime import date
from decimal import Decimal

import pytest

from bovis.domain.clock import FixedClock
from bovis.domain.errors import DomainError, ValidationError
from bovis.domain.pagination import Pagination
from bovis.domain.primitives import BusinessDate, normalize_name, quantize


class TestNormalizeName:
    """Names are normalized for stable comparisons and uniqueness."""

    def test_lowercases_input(self) -> None:
        assert normalize_name("Nelore") == "nelore"

    def test_strips_whitespace(self) -> None:
        assert normalize_name("  Angus  ") == "angus"

    def test_collapses_internal_whitespace(self) -> None:
        assert normalize_name("Brahman\tCross") == "brahman cross"

    def test_empty_string_raises(self) -> None:
        with pytest.raises(ValidationError):
            normalize_name("   ")


class TestQuantize:
    """Decimal values use ROUND_HALF_UP to two places."""

    def test_rounds_half_up(self) -> None:
        assert quantize(Decimal("2.345")) == Decimal("2.35")

    def test_rounds_down(self) -> None:
        assert quantize(Decimal("2.344")) == Decimal("2.34")

    def test_preserves_two_decimal_places(self) -> None:
        assert quantize(Decimal("2.5")) == Decimal("2.50")

    def test_rejects_negative(self) -> None:
        with pytest.raises(ValidationError):
            quantize(Decimal("-1.00"))


class TestBusinessDate:
    """Business dates are calendar dates that cannot be in the future."""

    def test_today_is_valid(self) -> None:
        clock = FixedClock(today=date(2026, 1, 15))
        business_date = BusinessDate(date(2026, 1, 15), clock=clock)
        assert business_date.value == date(2026, 1, 15)

    def test_past_date_is_valid(self) -> None:
        clock = FixedClock(today=date(2026, 1, 15))
        business_date = BusinessDate(date(2026, 1, 10), clock=clock)
        assert business_date.value == date(2026, 1, 10)

    def test_future_date_raises(self) -> None:
        clock = FixedClock(today=date(2026, 1, 15))
        with pytest.raises(ValidationError):
            BusinessDate(date(2026, 1, 20), clock=clock)


class TestPagination:
    """Pagination enforces bounded page sizes."""

    def test_defaults(self) -> None:
        pagination = Pagination()
        assert pagination.page == 1
        assert pagination.size == 20

    def test_requested_size_is_capped(self) -> None:
        pagination = Pagination(page=1, size=500, max_size=100)
        assert pagination.size == 100

    def test_negative_page_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Pagination(page=0)

    def test_negative_size_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Pagination(size=0)


class TestDomainErrors:
    """Domain errors expose stable English codes and messages."""

    def test_validation_error_has_code(self) -> None:
        error = ValidationError("invalid weight")
        assert error.code == "VALIDATION_ERROR"
        assert str(error) == "invalid weight"

    def test_domain_errors_are_exception_subclasses(self) -> None:
        assert issubclass(ValidationError, DomainError)
        assert issubclass(ValidationError, Exception)
