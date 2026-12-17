"""Domain time abstraction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class FixedClock:
    """Deterministic clock for tests."""

    today: date

    def current_date(self) -> date:
        """Return the fixed current date."""
        return self.today
