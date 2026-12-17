"""Unit tests for the weighing domain models and policies.

These tests define expected weighing invariants, GMD/matrix calculations, and
grouped-command rules before the application handlers are implemented.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from bovis.application.snapshots import audit_snapshot
from bovis.domain.errors import ValidationError
from bovis.domain.weighing import (
    BatchItemError,
    Weighing,
    WeighingBatchValidationError,
    calculate_average_gmd,
    calculate_gmd,
    calculate_interval_gmds,
    calculate_total_gain,
    normalize_weight,
)


class TestNormalizeWeight:
    """Weights are positive decimals quantized to two places."""

    def test_positive_weight_is_quantized(self) -> None:
        assert normalize_weight(Decimal("350.456")) == Decimal("350.46")

    def test_zero_weight_rejected(self) -> None:
        with pytest.raises(ValidationError):
            normalize_weight(Decimal("0"))

    def test_negative_weight_rejected(self) -> None:
        with pytest.raises(ValidationError):
            normalize_weight(Decimal("-1.00"))


class TestWeighing:
    """Weighing records enforce positivity, versions, and metadata."""

    def _valid_weighing(self, **overrides: object) -> Weighing:
        defaults = {
            "id": 1,
            "cattle_id": 100,
            "weight": Decimal("320.50"),
            "recorded_date": date(2026, 1, 10),
            "actor_id": 10,
            "created_at": datetime(2026, 1, 10, 9, 0),
            "updated_at": datetime(2026, 1, 10, 9, 0),
            "version": 1,
        }
        defaults.update(overrides)
        return Weighing(**defaults)

    def test_zero_weight_rejected(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_weighing(weight=Decimal("0"))

    def test_negative_weight_rejected(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_weighing(weight=Decimal("-5"))

    def test_requires_cattle_reference(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_weighing(cattle_id=0)

    def test_requires_actor(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_weighing(actor_id=0)

    def test_requires_positive_version(self) -> None:
        with pytest.raises(ValidationError):
            self._valid_weighing(version=0)

    def test_update_weight_and_description(self) -> None:
        weighing = self._valid_weighing(version=2)
        weighing.update(version=2, weight=Decimal("330.00"), description="After feed change")
        assert weighing.weight == Decimal("330.00")
        assert weighing.description == "After feed change"
        assert weighing.version == 3

    def test_stale_version_rejected(self) -> None:
        from bovis.domain.cattle import StaleVersionError

        weighing = self._valid_weighing(version=3)
        with pytest.raises(StaleVersionError):
            weighing.update(version=2, weight=Decimal("330.00"))

    def test_update_zero_weight_rejected(self) -> None:
        weighing = self._valid_weighing()
        with pytest.raises(ValidationError):
            weighing.update(version=1, weight=Decimal("0"))

    def test_public_dict_uses_snake_case_keys(self) -> None:
        weighing = self._valid_weighing()
        data = audit_snapshot(weighing)
        assert data["cattle_id"] == 100
        assert data["weight"] == Decimal("320.50")
        assert "actor_id" in data


class TestGmd:
    """GMD uses the latest two dated weighings on distinct dates."""

    def test_gmd_is_weight_difference_over_elapsed_days(self) -> None:
        gmd = calculate_gmd(
            previous_weight=Decimal("300.00"),
            previous_date=date(2026, 1, 1),
            latest_weight=Decimal("315.00"),
            latest_date=date(2026, 1, 15),
        )
        assert gmd == Decimal("1.07")

    def test_gmd_can_be_negative(self) -> None:
        gmd = calculate_gmd(
            previous_weight=Decimal("320.00"),
            previous_date=date(2026, 1, 1),
            latest_weight=Decimal("310.00"),
            latest_date=date(2026, 1, 11),
        )
        assert gmd == Decimal("-1.00")

    def test_gmd_with_same_dates_is_none(self) -> None:
        assert (
            calculate_gmd(
                previous_weight=Decimal("300.00"),
                previous_date=date(2026, 1, 1),
                latest_weight=Decimal("310.00"),
                latest_date=date(2026, 1, 1),
            )
            is None
        )

    def test_gmd_quantized_to_two_places(self) -> None:
        gmd = calculate_gmd(
            previous_weight=Decimal("100.00"),
            previous_date=date(2026, 1, 1),
            latest_weight=Decimal("100.50"),
            latest_date=date(2026, 1, 4),
        )
        assert gmd == Decimal("0.17")


class TestIntervalCalculations:
    """Matrix intervals derive per-interval GMD, average, and total gain."""

    def test_interval_gmds_require_both_weights(self) -> None:
        dates = [
            date(2026, 1, 1),
            date(2026, 1, 11),
            date(2026, 1, 21),
            date(2026, 1, 31),
        ]
        weights: dict[date, Decimal | None] = {
            date(2026, 1, 1): Decimal("100.00"),
            date(2026, 1, 11): None,
            date(2026, 1, 21): Decimal("115.00"),
            date(2026, 1, 31): Decimal("120.00"),
        }
        gmds = calculate_interval_gmds(dates, weights)
        assert gmds[0] is None
        assert gmds[1] is None
        assert gmds[2] == Decimal("0.50")

    def test_average_gmd_ignores_missing_intervals(self) -> None:
        average = calculate_average_gmd([None, Decimal("1.00"), Decimal("2.00")])
        assert average == Decimal("1.50")

    def test_average_gmd_is_none_without_intervals(self) -> None:
        assert calculate_average_gmd([None, None]) is None

    def test_total_gain_is_last_minus_first(self) -> None:
        dates = [date(2026, 1, 1), date(2026, 1, 11)]
        weights: dict[date, Decimal | None] = {
            date(2026, 1, 1): Decimal("100.00"),
            date(2026, 1, 11): Decimal("112.50"),
        }
        assert calculate_total_gain(dates, weights) == Decimal("12.50")

    def test_total_gain_is_none_with_single_weight(self) -> None:
        dates = [date(2026, 1, 1)]
        weights: dict[date, Decimal | None] = {date(2026, 1, 1): Decimal("100.00")}
        assert calculate_total_gain(dates, weights) is None


class TestBatchValidation:
    """Batch rules reject duplicate cattle and collect indexed errors."""

    def test_batch_error_carries_indexed_items(self) -> None:
        error = WeighingBatchValidationError(
            [
                BatchItemError(index=0, message="cattle not found"),
                BatchItemError(index=2, message="date cannot be in the future"),
            ],
        )
        assert error.code == "BATCH_VALIDATION_FAILED"
        assert error.errors[0].index == 0
        assert error.errors[1].index == 2

    def test_duplicate_cattle_in_batch_rejected(self) -> None:
        from bovis.domain.weighing import validate_batch_cattle_uniqueness

        items = [
            {"cattle_id": 1, "recorded_date": date(2026, 1, 10)},
            {"cattle_id": 1, "recorded_date": date(2026, 1, 11)},
        ]
        errors = validate_batch_cattle_uniqueness(items)
        assert len(errors) == 1
        assert errors[0].index == 1
