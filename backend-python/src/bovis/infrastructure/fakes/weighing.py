"""In-memory weighing repositories for unit tests."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from datetime import date
from decimal import Decimal
from typing import Any

from bovis.application.ports import Weighing, WeighingRepository
from bovis.domain.primitives import quantize


class InMemoryWeighingRepository(WeighingRepository):
    """In-memory weighing repository with staged deletes and cattle/date indexing."""

    def __init__(self) -> None:
        """Initialize empty committed, staged, and delete storage."""
        self._committed: dict[int, Weighing] = {}
        self._staged: dict[int, Weighing] = {}
        self._staged_deletes: set[int] = set()

    def _visible(self) -> list[Weighing]:
        """Return committed and staged weighings excluding staged deletes."""
        return [
            deepcopy(weighing)
            for weighing in {**self._committed, **self._staged}.values()
            if weighing.id not in self._staged_deletes
        ]

    async def grouped_summary_page(
        self, *, offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]:
        groups: dict[date, list[Decimal]] = {}
        for weighing in self._visible():
            groups.setdefault(weighing.recorded_date, []).append(weighing.weight)
        dates = sorted(groups, reverse=True)
        return [
            {
                "date": day.isoformat(),
                "count": len(groups[day]),
                "average_weight": quantize(sum(groups[day], Decimal(0)) / len(groups[day])),
            }
            for day in dates[offset : offset + limit]
        ], len(dates)

    async def get(self, weighing_id: int) -> Weighing | None:
        """Return a visible weighing by ID."""
        if weighing_id in self._staged_deletes:
            return None
        if weighing_id in self._staged:
            return deepcopy(self._staged[weighing_id])
        return deepcopy(self._committed.get(weighing_id))

    async def add(self, weighing: Weighing) -> None:
        """Stage a weighing for commit."""
        self._staged[weighing.id] = deepcopy(weighing)

    async def save(self, entity: Weighing) -> None:
        """Stage an explicit aggregate update."""
        self._staged[entity.id] = deepcopy(entity)

    async def delete(self, weighing_id: int) -> None:
        """Stage a weighing for deletion on commit."""
        self._staged_deletes.add(weighing_id)

    async def get_by_cattle_and_date(self, cattle_id: int, recorded_date: date) -> Weighing | None:
        """Return the weighing for one cattle and date, if any."""
        for weighing in self._visible():
            if weighing.cattle_id == cattle_id and weighing.recorded_date == recorded_date:
                return weighing
        return None

    async def list_by_cattle(self, cattle_id: int) -> list[Weighing]:
        """Return all weighings for one cattle ordered by date then ID."""
        weighings = [w for w in self._visible() if w.cattle_id == cattle_id]
        return sorted(weighings, key=lambda w: (w.recorded_date, w.id))

    async def get_latest_by_cattle(self, cattle_id: int) -> Weighing | None:
        recent = await self.list_latest_two_by_cattle(cattle_id)
        return recent[0] if recent else None

    async def list_latest_two_by_cattle(self, cattle_id: int) -> list[Weighing]:
        return sorted(
            (w for w in self._visible() if w.cattle_id == cattle_id),
            key=lambda w: (w.recorded_date, w.id),
            reverse=True,
        )[:2]

    async def count_by_cattle(self, cattle_id: int) -> int:
        return sum(w.cattle_id == cattle_id for w in self._visible())

    async def list_by_date(self, recorded_date: date) -> list[Weighing]:
        """Return all weighings on one date ordered by cattle ID."""
        weighings = [w for w in self._visible() if w.recorded_date == recorded_date]
        return sorted(weighings, key=lambda w: w.cattle_id)

    async def list_by_cattle_ids_and_dates(
        self,
        cattle_ids: Sequence[int],
        dates: Sequence[date],
    ) -> list[Weighing]:
        """Return weighings for the given cattle and dates in one pass."""
        id_set = set(cattle_ids)
        date_set = set(dates)
        weighings = [
            w for w in self._visible() if w.cattle_id in id_set and w.recorded_date in date_set
        ]
        return sorted(weighings, key=lambda w: (w.cattle_id, w.recorded_date))

    async def list_latest_per_cattle(self) -> list[Weighing]:
        """Return the latest weighing for each cattle that has any."""
        latest: dict[int, Weighing] = {}
        for weighing in self._visible():
            current = latest.get(weighing.cattle_id)
            if current is None or (weighing.recorded_date, weighing.id) > (
                current.recorded_date,
                current.id,
            ):
                latest[weighing.cattle_id] = weighing
        return sorted(latest.values(), key=lambda w: w.cattle_id)

    async def herd_summary_page(
        self, *, offset: int, limit: int
    ) -> tuple[list[tuple[Weighing, Weighing | None]], int]:
        """Page measured cattle, honoring staged changes and deletions."""
        ordered: dict[int, list[Weighing]] = {}
        for weighing in self._visible():
            ordered.setdefault(weighing.cattle_id, []).append(weighing)
        items: list[tuple[Weighing, Weighing | None]] = []
        for cattle_id in sorted(ordered)[offset : offset + limit]:
            weighings = ordered[cattle_id]
            ranked = sorted(weighings, key=lambda w: (w.recorded_date, w.id), reverse=True)
            items.append((ranked[0], ranked[1] if len(ranked) >= 2 else None))
        return items, len(ordered)

    async def list_all(self, limit: int) -> list[Weighing]:
        """Return up to ``limit`` weighings ordered by date and identifier."""
        return sorted(self._visible(), key=lambda w: (w.recorded_date, w.id))[:limit]

    def commit(self) -> None:
        """Apply staged additions and deletions to committed storage."""
        self._committed.update(deepcopy(self._staged))
        self._staged.clear()
        for weighing_id in self._staged_deletes:
            self._committed.pop(weighing_id, None)
        self._staged_deletes.clear()

    def rollback(self) -> None:
        """Discard staged additions and staged deletions."""
        self._staged.clear()
        self._staged_deletes.clear()

    @property
    def committed(self) -> dict[int, Weighing]:
        """Return committed weighings (read-only for assertions)."""
        return deepcopy(self._committed)

    @property
    def staged(self) -> dict[int, Weighing]:
        """Return staged weighings (read-only for assertions)."""
        return deepcopy(self._staged)

    @property
    def staged_deletes(self) -> set[int]:
        """Return staged deletion identifiers (read-only for assertions)."""
        return self._staged_deletes.copy()


__all__ = ["InMemoryWeighingRepository"]
