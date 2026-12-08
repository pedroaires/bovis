"""Production clock adapter."""

from __future__ import annotations

from datetime import date, datetime

from bovis.application.ports import Clock


class SystemClock(Clock):
    """Clock that returns the current system time."""

    def current_date(self) -> date:
        """Return the current system date."""
        return datetime.now().date()

    def now(self) -> datetime:
        """Return the current system datetime."""
        return datetime.now()


__all__ = ["SystemClock"]
