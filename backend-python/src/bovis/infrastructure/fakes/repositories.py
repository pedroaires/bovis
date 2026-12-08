"""In-memory generic repository for unit tests."""

from __future__ import annotations

from copy import deepcopy
from typing import TypeVar

T = TypeVar("T")


class InMemoryRepository[T]:
    """Generic in-memory repository that tracks staged and committed entities."""

    def __init__(self) -> None:
        """Initialize empty committed and staged storage."""
        self._committed: dict[int, T] = {}
        self._staged: dict[int, T] = {}

    async def get(self, entity_id: int) -> T | None:
        """Return a staged or committed entity by ID."""
        if entity_id in self._staged:
            return deepcopy(self._staged[entity_id])
        return deepcopy(self._committed.get(entity_id))

    async def add(self, entity: T) -> None:
        """Stage an entity for commit."""
        self._staged[id(entity)] = deepcopy(entity)

    async def list(self) -> list[T]:
        """Return all committed and staged entities."""
        return deepcopy(list({**self._committed, **self._staged}.values()))

    def stage(self, entity_id: int, entity: T) -> None:
        """Stage an entity under a specific identifier."""
        self._staged[entity_id] = deepcopy(entity)

    def commit(self) -> None:
        """Move staged entities to committed storage."""
        self._committed.update(deepcopy(self._staged))
        self._staged.clear()

    def rollback(self) -> None:
        """Discard staged entities."""
        self._staged.clear()

    @property
    def committed(self) -> dict[int, T]:
        """Return committed entities (read-only for assertions)."""
        return deepcopy(self._committed)

    @property
    def staged(self) -> dict[int, T]:
        """Return staged entities (read-only for assertions)."""
        return deepcopy(self._staged)
