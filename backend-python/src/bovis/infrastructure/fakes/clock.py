"""Deterministic clock for unit tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class FixedClock:
    """Clock that returns a fixed date and datetime."""

    today: date
    current_datetime: datetime | None = None

    def current_date(self) -> date:
        """Return the fixed current date."""
        return self.today

    def now(self) -> datetime:
        """Return the fixed current datetime."""
        if self.current_datetime is not None:
            return self.current_datetime
        return datetime.combine(self.today, datetime.min.time())
