"""In-memory cattle repositories for unit tests."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy

from bovis.application.ports import (
    Breed,
    BreedRepository,
    Cattle,
    CattleRepository,
    CattleStatusEvent,
    CattleStatusEventRepository,
)
from bovis.domain.cattle import CattleOrigin, CattleStatus, normalize_breed_name


class InMemoryBreedRepository(BreedRepository):
    """In-memory breed catalog repository."""

    def __init__(self) -> None:
        """Initialize empty committed and staged storage."""
        self._committed: dict[int, Breed] = {}
        self._staged: dict[int, Breed] = {}

    async def get(self, breed_id: int) -> Breed | None:
        """Return a staged or committed breed by ID."""
        if breed_id in self._staged:
            return deepcopy(self._staged[breed_id])
        return deepcopy(self._committed.get(breed_id))

    async def get_by_name(self, name: str) -> Breed | None:
        """Return a breed by normalized name."""
        normalized = normalize_breed_name(name)
        for breed in {**self._committed, **self._staged}.values():
            if breed.name == normalized:
                return deepcopy(breed)
        return None

    async def add(self, breed: Breed) -> None:
        """Stage a breed for commit."""
        self._staged[breed.id] = deepcopy(breed)

    async def list(self) -> list[Breed]:
        """Return all committed and staged breeds ordered by ID."""
        return sorted(
            deepcopy(list({**self._committed, **self._staged}.values())),
            key=lambda b: b.id,
        )

    async def delete(self, breed_id: int) -> None:
        """Remove a breed from staged and committed storage."""
        self._staged.pop(breed_id, None)
        self._committed.pop(breed_id, None)

    def commit(self) -> None:
        """Move staged breeds to committed storage."""
        self._committed.update(deepcopy(self._staged))
        self._staged.clear()

    def rollback(self) -> None:
        """Discard staged breeds."""
        self._staged.clear()

    @property
    def committed(self) -> dict[int, Breed]:
        """Return committed breeds (read-only for assertions)."""
        return deepcopy(self._committed)

    @property
    def staged(self) -> dict[int, Breed]:
        """Return staged breeds (read-only for assertions)."""
        return deepcopy(self._staged)


class InMemoryCattleRepository(CattleRepository):
    """In-memory cattle repository with number indexing."""

    def __init__(self) -> None:
        """Initialize empty committed and staged storage."""
        self._committed: dict[int, Cattle] = {}
        self._staged: dict[int, Cattle] = {}
        self.lock_requests: list[int] = []

    async def lock_cattle(self, cattle_ids: Sequence[int]) -> list[Cattle]:
        """Record sorted unique lock requests and return detached domain entities."""
        result = []
        for cattle_id in sorted(set(cattle_ids)):
            self.lock_requests.append(cattle_id)
            cattle = await self.get(cattle_id)
            if cattle is not None:
                result.append(cattle)
        return result

    async def save(self, entity: Cattle) -> None:
        """Stage an explicit aggregate update."""
        self._staged[entity.id] = deepcopy(entity)

    async def get(self, cattle_id: int) -> Cattle | None:
        """Return a staged or committed cattle by ID."""
        if cattle_id in self._staged:
            return deepcopy(self._staged[cattle_id])
        return deepcopy(self._committed.get(cattle_id))

    async def get_by_number_and_operational(self, cattle_number: str) -> Cattle | None:
        """Return the operational cattle with the given number."""
        matches = await self.list_operational_by_number(cattle_number)
        return matches[0] if matches else None

    async def list_operational_by_number(self, cattle_number: str) -> list[Cattle]:
        return sorted(
            (
                deepcopy(c)
                for c in {**self._committed, **self._staged}.values()
                if c.cattle_number == cattle_number.strip() and c.is_operational()
            ),
            key=lambda c: c.id,
        )

    async def add(self, cattle: Cattle) -> None:
        """Stage a cattle record for commit."""
        self._staged[cattle.id] = deepcopy(cattle)

    async def list_operational_by_numbers(
        self, cattle_numbers: Sequence[str]
    ) -> dict[str, list[Cattle]]:
        numbers = {number.strip() for number in cattle_numbers}
        grouped: dict[str, list[Cattle]] = {}
        for cattle in sorted(
            {**self._committed, **self._staged}.values(), key=lambda cattle: cattle.id
        ):
            if cattle.cattle_number in numbers and cattle.is_operational():
                grouped.setdefault(cattle.cattle_number, []).append(deepcopy(cattle))
        return grouped

    async def list_all(self) -> list[Cattle]:
        """Return all cattle ordered by ID."""
        return sorted(
            deepcopy(list({**self._committed, **self._staged}.values())),
            key=lambda c: c.id,
        )

    async def search(
        self,
        *,
        cattle_number: str | None = None,
        breed_id: int | None = None,
        status: CattleStatus | None = None,
        origin: CattleOrigin | None = None,
        archived: bool | None = None,
    ) -> list[Cattle]:
        """Return matching cattle ordered by ID."""
        results: list[Cattle] = []
        for cattle in {**self._committed, **self._staged}.values():
            if cattle_number is not None and cattle.cattle_number != cattle_number:
                continue
            if breed_id is not None and cattle.breed_id != breed_id:
                continue
            if status is not None and cattle.status != status:
                continue
            if origin is not None and cattle.origin != origin:
                continue
            if archived is not None and (cattle.archived_at is not None) != archived:
                continue
            results.append(deepcopy(cattle))
        return sorted(results, key=lambda c: c.id)

    async def count_by_breed_id(self, breed_id: int) -> int:
        """Return the number of cattle referencing the breed."""
        return sum(
            1
            for cattle in {**self._committed, **self._staged}.values()
            if cattle.breed_id == breed_id
        )

    def commit(self) -> None:
        """Move staged cattle to committed storage."""
        self._committed.update(deepcopy(self._staged))
        self._staged.clear()

    def rollback(self) -> None:
        """Discard staged cattle."""
        self._staged.clear()

    @property
    def committed(self) -> dict[int, Cattle]:
        """Return committed cattle (read-only for assertions)."""
        return deepcopy(self._committed)

    @property
    def staged(self) -> dict[int, Cattle]:
        """Return staged cattle (read-only for assertions)."""
        return deepcopy(self._staged)


class InMemoryCattleStatusEventRepository(CattleStatusEventRepository):
    """In-memory cattle status event repository."""

    def __init__(self) -> None:
        """Initialize empty committed and staged storage."""
        self._committed: dict[int, CattleStatusEvent] = {}
        self._staged: dict[int, CattleStatusEvent] = {}

    async def get(self, event_id: int) -> CattleStatusEvent | None:
        """Return a staged or committed event by ID."""
        if event_id in self._staged:
            return deepcopy(self._staged[event_id])
        return deepcopy(self._committed.get(event_id))

    async def add(self, event: CattleStatusEvent) -> None:
        """Stage an event for commit."""
        self._staged[event.id] = deepcopy(event)

    async def list_by_cattle(self, cattle_id: int) -> list[CattleStatusEvent]:
        """Return all events for a cattle ordered by effective date then ID."""
        events = [
            deepcopy(event)
            for event in {**self._committed, **self._staged}.values()
            if event.cattle_id == cattle_id
        ]
        return sorted(events, key=lambda e: (e.effective_date, e.id))

    def commit(self) -> None:
        """Move staged events to committed storage."""
        self._committed.update(deepcopy(self._staged))
        self._staged.clear()

    def rollback(self) -> None:
        """Discard staged events."""
        self._staged.clear()

    @property
    def committed(self) -> dict[int, CattleStatusEvent]:
        """Return committed events (read-only for assertions)."""
        return deepcopy(self._committed)

    @property
    def staged(self) -> dict[int, CattleStatusEvent]:
        """Return staged events (read-only for assertions)."""
        return deepcopy(self._staged)


__all__ = [
    "InMemoryBreedRepository",
    "InMemoryCattleRepository",
    "InMemoryCattleStatusEventRepository",
]
