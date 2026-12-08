"""Weighing domain models, calculations, and grouped-command rules.

Pure Python entities for independent herd measurements. Weighings are never
created, owned, edited, or deleted by commercial transactions.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .cattle import StaleVersionError
from .errors import DomainError, ValidationError
from .primitives import quantize_signed


class WeighingError(DomainError):
    """Base class for weighing-domain errors."""

    code: str = "WEIGHING_ERROR"


class WeighingNotFoundError(WeighingError):
    """Raised when a referenced weighing does not exist."""

    code: str = "WEIGHING_NOT_FOUND"


class DuplicateDailyWeighingError(WeighingError):
    """Raised when a weighing already exists for the cattle and date."""

    code: str = "DUPLICATE_DAILY_WEIGHING"


@dataclass(frozen=True)
class BatchItemError:
    """One indexed validation failure inside a weighing batch."""

    index: int
    message: str


class WeighingBatchValidationError(WeighingError):
    """Raised when at least one batch item fails validation.

    Carries indexed errors so clients can identify failing items. No item from
    the batch is persisted.
    """

    code: str = "BATCH_VALIDATION_FAILED"

    def __init__(self, errors: Sequence[BatchItemError]) -> None:
        """Initialize with indexed item errors."""
        super().__init__("one or more batch items are invalid")
        self.errors = list(errors)


def normalize_weight(value: Decimal) -> Decimal:
    """Validate and quantize a positive weighing weight in kilograms.

    Args:
        value: Raw decimal weight.

    Returns:
        Quantized positive weight.

    Raises:
        ValidationError: When the weight is zero or negative.
    """
    if value <= 0:
        raise ValidationError("weight must be positive")
    return quantize_signed(value)


@dataclass
class Weighing:
    """Independent cattle weight measurement."""

    id: int
    cattle_id: int
    weight: Decimal
    recorded_date: date
    actor_id: int
    created_at: datetime
    updated_at: datetime
    version: int
    description: str | None = None

    def __post_init__(self) -> None:
        """Validate invariants after construction."""
        if self.id < 1:
            raise ValidationError("weighing id must be positive")
        if self.cattle_id < 1:
            raise ValidationError("cattle id must be positive")
        if self.actor_id < 1:
            raise ValidationError("actor id must be positive")
        if self.version < 1:
            raise ValidationError("version must be positive")
        self.weight = normalize_weight(self.weight)

    def update(
        self,
        *,
        version: int,
        weight: Decimal | None = None,
        description: str | None = None,
    ) -> None:
        """Correct mutable weighing fields using an optimistic version."""
        if version != self.version:
            raise StaleVersionError("stale version")
        if weight is not None:
            self.weight = normalize_weight(weight)
        if description is not None:
            self.description = description if description.strip() else None
        self.version += 1

    def public_dict(self) -> dict[str, object]:
        """Return public weighing fields as a dictionary."""
        return {
            "id": self.id,
            "cattle_id": self.cattle_id,
            "weight": self.weight,
            "recorded_date": self.recorded_date.isoformat(),
            "description": self.description,
            "actor_id": self.actor_id,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "version": self.version,
        }


def calculate_gmd(
    *,
    previous_weight: Decimal,
    previous_date: date,
    latest_weight: Decimal,
    latest_date: date,
) -> Decimal | None:
    """Calculate average daily gain from the latest two dated weighings.

    Returns ``None`` when both weighings share a date, matching the rule that
    GMD requires distinct dates.
    """
    elapsed_days = (latest_date - previous_date).days
    if elapsed_days <= 0:
        return None
    difference = latest_weight - previous_weight
    return quantize_signed(difference / Decimal(elapsed_days))


def calculate_interval_gmds(
    dates: Sequence[date],
    weights: Mapping[date, Decimal | None],
) -> list[Decimal | None]:
    """Return per-interval GMD values between consecutive selected dates.

    An interval is ``None`` when either bounding weight is missing.
    """
    intervals: list[Decimal | None] = []
    for index in range(len(dates) - 1):
        first_date, second_date = dates[index], dates[index + 1]
        first_weight = weights.get(first_date)
        second_weight = weights.get(second_date)
        if first_weight is None or second_weight is None:
            intervals.append(None)
            continue
        intervals.append(
            calculate_gmd(
                previous_weight=first_weight,
                previous_date=first_date,
                latest_weight=second_weight,
                latest_date=second_date,
            ),
        )
    return intervals


def calculate_average_gmd(interval_gmds: Sequence[Decimal | None]) -> Decimal | None:
    """Return the mean of non-null interval GMD values, or ``None``."""
    present = [value for value in interval_gmds if value is not None]
    if not present:
        return None
    total = sum(present, Decimal(0))
    return quantize_signed(total / Decimal(len(present)))


def calculate_total_gain(
    dates: Sequence[date],
    weights: Mapping[date, Decimal | None],
) -> Decimal | None:
    """Return last minus first weight across selected dates, or ``None``."""
    known = [weight for day in dates if (weight := weights.get(day)) is not None]
    if len(known) < 2:
        return None
    return quantize_signed(known[-1] - known[0])


def validate_batch_cattle_uniqueness(
    items: Sequence[Mapping[str, Any]],
) -> list[BatchItemError]:
    """Reject batch items referencing the same cattle more than once."""
    seen: dict[int, int] = {}
    errors: list[BatchItemError] = []
    for index, item in enumerate(items):
        cattle_id = int(item["cattle_id"])
        if cattle_id in seen:
            errors.append(
                BatchItemError(index=index, message="duplicate cattle within the batch"),
            )
            continue
        seen[cattle_id] = index
    return errors


MAX_MATRIX_DATES = 12
MAX_MATRIX_ROWS = 100


@dataclass(frozen=True)
class WeightMatrixRow:
    """One cattle row of the weight comparison matrix."""

    cattle_id: int
    cattle_number: str
    weights: tuple[Decimal | None, ...]
    interval_gmds: tuple[Decimal | None, ...]
    average_gmd: Decimal | None
    total_gain: Decimal | None


@dataclass(frozen=True)
class WeightMatrixResult:
    """Deterministic weight comparison matrix shared by reports and exports."""

    dates: tuple[date, ...]
    rows: tuple[WeightMatrixRow, ...]


def validate_matrix_dates(
    dates: Sequence[date],
    *,
    current_date: date,
    max_dates: int = MAX_MATRIX_DATES,
) -> list[date]:
    """Validate report selector dates and return them sorted ascending.

    Raises:
        ValidationError: When dates are duplicated, empty, future, or exceed
            the configured limit.
    """
    if not dates:
        raise ValidationError("at least one report date is required")
    if len(set(dates)) != len(dates):
        raise ValidationError("report dates must be distinct")
    if len(dates) > max_dates:
        raise ValidationError(f"at most {max_dates} report dates are allowed")
    for reported_date in dates:
        if reported_date > current_date:
            raise ValidationError("date cannot be in the future")
    return sorted(dates)


def build_weight_matrix(
    *,
    cattle_labels: Mapping[int, str],
    dates: Sequence[date],
    weights: Mapping[tuple[int, date], Decimal],
    max_rows: int = MAX_MATRIX_ROWS,
) -> WeightMatrixResult:
    """Build the deterministic matrix from one weights lookup.

    Args:
        cattle_labels: Permanent cattle ID to cattle number for row labels.
        dates: Distinct selector dates, already validated and sorted.
        weights: Weight lookup keyed by ``(cattle_id, date)``.
        max_rows: Explicit upper bound for returned rows.
    """
    ordered_dates = list(dates)
    rows: list[WeightMatrixRow] = []
    for cattle_id in sorted(cattle_labels):
        if len(rows) >= max_rows:
            break
        row_weights: list[Decimal | None] = [weights.get((cattle_id, day)) for day in ordered_dates]
        weight_map: dict[date, Decimal | None] = dict(zip(ordered_dates, row_weights, strict=True))
        interval_gmds = calculate_interval_gmds(ordered_dates, weight_map)
        rows.append(
            WeightMatrixRow(
                cattle_id=cattle_id,
                cattle_number=cattle_labels[cattle_id],
                weights=tuple(row_weights),
                interval_gmds=tuple(interval_gmds),
                average_gmd=calculate_average_gmd(interval_gmds),
                total_gain=calculate_total_gain(ordered_dates, weight_map),
            ),
        )
    return WeightMatrixResult(dates=tuple(ordered_dates), rows=tuple(rows))


__all__ = [
    "WeighingError",
    "WeighingNotFoundError",
    "DuplicateDailyWeighingError",
    "BatchItemError",
    "WeighingBatchValidationError",
    "normalize_weight",
    "Weighing",
    "calculate_gmd",
    "calculate_interval_gmds",
    "calculate_average_gmd",
    "calculate_total_gain",
    "validate_batch_cattle_uniqueness",
    "MAX_MATRIX_DATES",
    "MAX_MATRIX_ROWS",
    "WeightMatrixRow",
    "WeightMatrixResult",
    "validate_matrix_dates",
    "build_weight_matrix",
]
