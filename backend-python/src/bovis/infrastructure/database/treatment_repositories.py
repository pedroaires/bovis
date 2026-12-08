"""SQLAlchemy-backed medication and treatment repositories.

Repositories stage changes through the shared async session and never commit
independently. Treatment history queries use deterministic reverse-
chronological ordering without database integration tests in this change.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from bovis.application.ports import Medication, MedicationRepository, Treatment, TreatmentRepository
from bovis.domain.treatment import TreatmentItem as DomainTreatmentItem
from bovis.domain.treatment import normalize_medication_name
from bovis.infrastructure.database.models import Medication as MedicationORM
from bovis.infrastructure.database.models import Treatment as TreatmentORM
from bovis.infrastructure.database.models import TreatmentItem as TreatmentItemORM


class SQLAlchemyMedicationRepository(MedicationRepository):
    """SQLAlchemy implementation of the medication repository port."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize with the shared async session."""
        self._session = session

    async def get(self, medication_id: int) -> Medication | None:
        """Return the medication with the given permanent identifier."""
        return await self._session.get(MedicationORM, medication_id)

    async def get_by_name(self, name: str) -> Medication | None:
        """Return the medication with the given normalized name, if any."""
        result = await self._session.execute(
            select(MedicationORM).where(MedicationORM.name == normalize_medication_name(name)),
        )
        return result.scalar_one_or_none()

    async def add(self, medication: Medication) -> None:
        """Stage a medication for insertion on the next flush/commit.

        When a domain ``Medication`` is supplied, it is converted to the ORM
        model before staging.
        """
        if isinstance(medication, MedicationORM):
            self._session.add(medication)
            return
        orm_medication = MedicationORM(
            id=medication.id,
            name=medication.name,
            display_name=medication.display_name,
            active=medication.active,
            notes=medication.notes,
            created_at=medication.created_at,
            updated_at=medication.updated_at,
            version=medication.version,
        )
        self._session.add(orm_medication)

    async def list(self) -> list[Medication]:
        """Return all medications ordered by identifier."""
        result = await self._session.execute(select(MedicationORM).order_by(MedicationORM.id))
        return list(result.scalars().all())


class SQLAlchemyTreatmentRepository(TreatmentRepository):
    """SQLAlchemy implementation of the treatment repository port."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize with the shared async session."""
        self._session = session

    async def get(self, treatment_id: int) -> Treatment | None:
        """Return the treatment with the given permanent identifier."""
        result = await self._session.execute(
            select(TreatmentORM)
            .where(TreatmentORM.id == treatment_id)
            .options(selectinload(TreatmentORM.items))
        )
        return result.scalar_one_or_none()

    async def add(self, treatment: Treatment) -> None:
        """Stage a treatment and its items for insertion on the next flush.

        When a domain ``Treatment`` is supplied, it is converted to the ORM
        model together with every item before staging.
        """
        if isinstance(treatment, TreatmentORM):
            self._session.add(treatment)
            return
        orm_treatment = TreatmentORM(
            id=treatment.id,
            cattle_id=treatment.cattle_id,
            administration_date=treatment.administration_date,
            description=treatment.description,
            veterinarian=treatment.veterinarian,
            withdrawal_date=treatment.withdrawal_date,
            actor_id=treatment.actor_id,
            created_at=treatment.created_at,
            updated_at=treatment.updated_at,
            version=treatment.version,
            items=[
                TreatmentItemORM(
                    id=item.id,
                    treatment_id=item.treatment_id,
                    medication_id=item.medication_id,
                    dosage=item.dosage,
                    unit=item.unit,
                    route=item.route,
                    notes=item.notes,
                    created_at=item.created_at,
                    updated_at=item.updated_at,
                )
                for item in treatment.items
            ],
        )
        self._session.add(orm_treatment)

    async def delete(self, treatment_id: int) -> None:
        """Mark a treatment row (and its items) for deletion on flush/commit."""
        treatment = await self._session.get(TreatmentORM, treatment_id)
        if treatment is not None:
            await self._session.delete(treatment)

    async def replace_items(
        self, treatment: Treatment, items: Sequence[DomainTreatmentItem]
    ) -> None:
        """Convert validated domain items before assigning an ORM relationship."""
        treatment.items = [
            TreatmentItemORM(
                id=item.id,
                treatment_id=item.treatment_id,
                medication_id=item.medication_id,
                dosage=item.dosage,
                unit=item.unit,
                route=item.route,
                notes=item.notes,
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
            for item in items
        ]

    async def list_by_cattle(
        self, cattle_id: int, *, offset: int = 0, limit: int = 200
    ) -> list[Treatment]:
        """Return treatments for one cattle in reverse-chronological order."""
        result = await self._session.execute(
            select(TreatmentORM)
            .where(TreatmentORM.cattle_id == cattle_id)
            .options(selectinload(TreatmentORM.items))
            .order_by(TreatmentORM.administration_date.desc(), TreatmentORM.id.desc())
            .offset(offset)
            .limit(limit),
        )
        return list(cast("list[Treatment]", result.scalars().all()))

    async def count_by_cattle(self, cattle_id: int) -> int:
        """Count retained records without loading treatment aggregates."""
        result = await self._session.execute(
            select(func.count())
            .select_from(TreatmentORM)
            .where(TreatmentORM.cattle_id == cattle_id)
        )
        return int(result.scalar_one())


__all__ = [
    "SQLAlchemyMedicationRepository",
    "SQLAlchemyTreatmentRepository",
]
