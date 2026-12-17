"""Cattle lifecycle timeline policy.

Evaluates effective dates and transitions against the append-only status
history. The policy is pure Python and accepts only dates/events so it can be
used by cattle, weighing, treatment, and transaction use cases.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from .cattle import CattleStatus
from .errors import DomainError


class LifecycleDateConflictError(DomainError):
    """Raised when a business date conflicts with retained lifecycle history.

    A date outside any on-farm interval or superseded by later history is a
    state conflict rather than a validation failure.
    """

    code: str = "LIFECYCLE_DATE_CONFLICT"


class HasEffectiveDate(Protocol):
    """Lifecycle event carrying a calendar effective date and new status."""

    effective_date: date
    new_status: CattleStatus


@dataclass(frozen=True)
class LifecycleInterval:
    """One contiguous period when cattle was on-farm."""

    start: date
    end: date | None


class LifecycleTimeline:
    """Evaluates dates against a cattle status history."""

    def __init__(self, events: Sequence[HasEffectiveDate]) -> None:
        """Initialize with sorted status events.

        Args:
            events: Status events sorted by effective date then creation order.
        """
        self._events = list(events)

    @classmethod
    def from_status_events(
        cls,
        events: Sequence[HasEffectiveDate],
    ) -> LifecycleTimeline:
        """Create a timeline from status events, sorting deterministically."""
        sorted_events = sorted(events, key=lambda e: (e.effective_date, getattr(e, "id", 0)))
        return cls(sorted_events)

    def on_farm_intervals(self) -> list[LifecycleInterval]:
        """Return contiguous on-farm periods derived from status events."""
        intervals: list[LifecycleInterval] = []
        current_start: date | None = None
        for event in self._events:
            new_status = event.new_status
            if new_status == CattleStatus.ON_FARM and current_start is None:
                current_start = event.effective_date
            elif new_status != CattleStatus.ON_FARM and current_start is not None:
                intervals.append(LifecycleInterval(start=current_start, end=event.effective_date))
                current_start = None
        if current_start is not None:
            intervals.append(LifecycleInterval(start=current_start, end=None))
        return intervals

    def is_on_farm_at(self, target: date) -> bool:
        """Return True when the target date falls inside an on-farm interval."""
        for interval in self.on_farm_intervals():
            if target < interval.start:
                continue
            if interval.end is None or target <= interval.end:
                return True
        return False

    def latest_status_date(self) -> date | None:
        """Return the latest effective date in the status history, if any."""
        if not self._events:
            return None
        return max(event.effective_date for event in self._events)

    def has_later_status_history_than(self, target: date) -> bool:
        """Return True when any status event is strictly later than target."""
        return any(event.effective_date > target for event in self._events)

    def validate_transition_date(
        self,
        *,
        target: date,
        require_on_farm: bool = True,
    ) -> None:
        """Validate a proposed lifecycle transition date.

        Args:
            target: Proposed effective date.
            require_on_farm: When True, the target must fall inside an on-farm
                interval.

        Raises:
            LifecycleDateConflictError: When the date is outside an on-farm
                interval or conflicts with later status history.
        """
        if require_on_farm and not self.is_on_farm_at(target):
            raise LifecycleDateConflictError("effective date is outside an on-farm period")
        if self.has_later_status_history_than(target):
            raise LifecycleDateConflictError("effective date conflicts with later status history")


__all__ = [
    "HasEffectiveDate",
    "LifecycleInterval",
    "LifecycleTimeline",
    "LifecycleDateConflictError",
]
