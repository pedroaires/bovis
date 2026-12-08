"""Unit tests for the cattle lifecycle timeline policy."""

from __future__ import annotations

from datetime import date

import pytest

from bovis.domain.cattle import CattleStatus, CattleStatusEvent
from bovis.domain.lifecycle import LifecycleDateConflictError, LifecycleTimeline


def _event(
    event_id: int,
    new_status: CattleStatus,
    effective_date: date,
    previous_status: CattleStatus | None = None,
) -> CattleStatusEvent:
    from datetime import datetime

    return CattleStatusEvent(
        id=event_id,
        cattle_id=1,
        previous_status=previous_status,
        new_status=new_status,
        effective_date=effective_date,
        actor_id=10,
        created_at=datetime(2026, 1, 15, 10, 0),
    )


class TestOnFarmIntervals:
    """Timeline derives on-farm intervals from status events."""

    def test_direct_registration_creates_open_interval(self) -> None:
        events = [_event(1, CattleStatus.ON_FARM, date(2026, 1, 10))]
        timeline = LifecycleTimeline.from_status_events(events)
        intervals = timeline.on_farm_intervals()
        assert len(intervals) == 1
        assert intervals[0].start == date(2026, 1, 10)
        assert intervals[0].end is None

    def test_death_closes_interval(self) -> None:
        events = [
            _event(1, CattleStatus.ON_FARM, date(2026, 1, 10)),
            _event(2, CattleStatus.DEAD, date(2026, 1, 20), previous_status=CattleStatus.ON_FARM),
        ]
        timeline = LifecycleTimeline.from_status_events(events)
        intervals = timeline.on_farm_intervals()
        assert len(intervals) == 1
        assert intervals[0].end == date(2026, 1, 20)

    def test_reversal_restores_on_farm(self) -> None:
        events = [
            _event(1, CattleStatus.ON_FARM, date(2026, 1, 10)),
            _event(2, CattleStatus.SOLD, date(2026, 1, 20), previous_status=CattleStatus.ON_FARM),
            _event(3, CattleStatus.ON_FARM, date(2026, 1, 25), previous_status=CattleStatus.SOLD),
        ]
        timeline = LifecycleTimeline.from_status_events(events)
        intervals = timeline.on_farm_intervals()
        assert len(intervals) == 2
        assert intervals[0].end == date(2026, 1, 20)
        assert intervals[1].start == date(2026, 1, 25)


class TestDateValidation:
    """Timeline accepts or rejects dates based on history."""

    def test_date_inside_on_farm_interval_is_valid(self) -> None:
        events = [
            _event(1, CattleStatus.ON_FARM, date(2026, 1, 10)),
            _event(2, CattleStatus.DEAD, date(2026, 1, 20), previous_status=CattleStatus.ON_FARM),
        ]
        timeline = LifecycleTimeline.from_status_events(events)
        assert timeline.is_on_farm_at(date(2026, 1, 15))
        assert not timeline.is_on_farm_at(date(2026, 1, 21))

    def test_date_before_registration_is_not_on_farm(self) -> None:
        events = [_event(1, CattleStatus.ON_FARM, date(2026, 1, 10))]
        timeline = LifecycleTimeline.from_status_events(events)
        assert not timeline.is_on_farm_at(date(2026, 1, 5))

    def test_later_status_history_blocks_backdated_transition(self) -> None:
        events = [
            _event(1, CattleStatus.ON_FARM, date(2026, 1, 10)),
            _event(2, CattleStatus.DEAD, date(2026, 1, 20), previous_status=CattleStatus.ON_FARM),
        ]
        timeline = LifecycleTimeline.from_status_events(events)
        with pytest.raises(LifecycleDateConflictError):
            timeline.validate_transition_date(target=date(2026, 1, 15))

    def test_transition_on_latest_date_is_allowed(self) -> None:
        events = [_event(1, CattleStatus.ON_FARM, date(2026, 1, 10))]
        timeline = LifecycleTimeline.from_status_events(events)
        timeline.validate_transition_date(target=date(2026, 1, 15))

    def test_date_outside_on_farm_period_rejected(self) -> None:
        events = [
            _event(1, CattleStatus.ON_FARM, date(2026, 1, 10)),
            _event(2, CattleStatus.DEAD, date(2026, 1, 20), previous_status=CattleStatus.ON_FARM),
        ]
        timeline = LifecycleTimeline.from_status_events(events)
        with pytest.raises(LifecycleDateConflictError):
            timeline.validate_transition_date(target=date(2026, 1, 21), require_on_farm=True)
