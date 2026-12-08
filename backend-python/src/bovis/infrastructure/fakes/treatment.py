"""In-memory medication and treatment repositories for unit tests."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy

from bovis.application.ports import Medication, MedicationRepository, Treatment, TreatmentRepository
from bovis.domain.treatment import TreatmentItem as DomainTreatmentItem
from bovis.domain.treatment import normalize_medication_name


class InMemoryMedicationRepository(MedicationRepository):
    """In-memory medication catalog repository."""

    def __init__(self) -> None:
        """Initialize empty committed and staged storage."""
        self._committed: dict[int, Medication] = {}
        self._staged: dict[int, Medication] = {}

    async def get(self, medication_id: int) -> Medication | None:
        """Return a staged or committed medication by ID."""
        if medication_id in self._staged:
            return self._staged[medication_id]
        if medication_id in self._committed:
            self._staged[medication_id] = deepcopy(self._committed[medication_id])
            return self._staged[medication_id]
        return None

    async def get_by_name(self, name: str) -> Medication | None:
        """Return a medication by normalized name."""
        normalized = normalize_medication_name(name)
        for medication in {**self._committed, **self._staged}.values():
            if medication.name == normalized:
                return await self.get(medication.id)
        return None

    async def add(self, medication: Medication) -> None:
        """Stage a medication for commit."""
        self._staged[medication.id] = medication

    async def list(self) -> list[Medication]:
        """Return all committed and staged medications ordered by ID."""
        return sorted(
            {**self._committed, **self._staged}.values(),
            key=lambda m: m.id,
        )

    def commit(self) -> None:
        """Move staged medications to committed storage."""
        self._committed.update(deepcopy(self._staged))
        self._staged.clear()

    def rollback(self) -> None:
        """Discard staged medications."""
        self._staged.clear()

    @property
    def committed(self) -> dict[int, Medication]:
        """Return committed medications (read-only for assertions)."""
        return self._committed.copy()

    @property
    def staged(self) -> dict[int, Medication]:
        """Return staged medications (read-only for assertions)."""
        return self._staged.copy()


class InMemoryTreatmentRepository(TreatmentRepository):
    """In-memory treatment repository with staged deletes."""

    def __init__(self) -> None:
        """Initialize empty committed, staged, and delete storage."""
        self._committed: dict[int, Treatment] = {}
        self._staged: dict[int, Treatment] = {}
        self._staged_deletes: set[int] = set()

    def _visible(self) -> list[Treatment]:
        """Return committed and staged treatments excluding staged deletes."""
        return [
            treatment
            for treatment in {**self._committed, **self._staged}.values()
            if treatment.id not in self._staged_deletes
        ]

    async def get(self, treatment_id: int) -> Treatment | None:
        """Return a visible treatment by ID."""
        if treatment_id in self._staged_deletes:
            return None
        if treatment_id in self._staged:
            return self._staged[treatment_id]
        if treatment_id in self._committed:
            self._staged[treatment_id] = deepcopy(self._committed[treatment_id])
            return self._staged[treatment_id]
        return None

    async def add(self, treatment: Treatment) -> None:
        """Stage a treatment (with items) for commit."""
        self._staged[treatment.id] = treatment

    async def delete(self, treatment_id: int) -> None:
        """Stage a treatment for deletion on commit."""
        self._staged_deletes.add(treatment_id)

    async def replace_items(
        self, treatment: Treatment, items: Sequence[DomainTreatmentItem]
    ) -> None:
        """Stage a full item replacement without touching committed storage."""
        treatment.items = list(items)

    async def list_by_cattle(
        self, cattle_id: int, *, offset: int = 0, limit: int = 200
    ) -> list[Treatment]:
        """Return treatments for one cattle in reverse-chronological order."""
        treatments = [t for t in self._visible() if t.cattle_id == cattle_id]
        return sorted(treatments, key=lambda t: (t.administration_date, t.id), reverse=True)[
            offset : offset + limit
        ]

    async def count_by_cattle(self, cattle_id: int) -> int:
        """Count visible retained treatments."""
        return sum(t.cattle_id == cattle_id for t in self._visible())

    def commit(self) -> None:
        """Apply staged additions and deletions to committed storage."""
        self._committed.update(deepcopy(self._staged))
        self._staged.clear()
        for treatment_id in self._staged_deletes:
            self._committed.pop(treatment_id, None)
        self._staged_deletes.clear()

    def rollback(self) -> None:
        """Discard staged additions and staged deletions."""
        self._staged.clear()
        self._staged_deletes.clear()

    @property
    def committed(self) -> dict[int, Treatment]:
        """Return committed treatments (read-only for assertions)."""
        return self._committed.copy()

    @property
    def staged(self) -> dict[int, Treatment]:
        """Return staged treatments (read-only for assertions)."""
        return self._staged.copy()

    @property
    def staged_deletes(self) -> set[int]:
        """Return staged deletion identifiers (read-only for assertions)."""
        return self._staged_deletes.copy()


__all__ = [
    "InMemoryMedicationRepository",
    "InMemoryTreatmentRepository",
]
