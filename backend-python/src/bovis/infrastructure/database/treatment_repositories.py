"""Medication and treatment persistence; repositories never commit."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from bovis.application.ports import MedicationRepository, TreatmentRepository
from bovis.domain.cattle import StaleVersionError
from bovis.domain.treatment import Medication, Treatment, normalize_medication_name
from bovis.infrastructure.database.models import Medication as MedicationORM
from bovis.infrastructure.database.models import Treatment as TreatmentORM
from bovis.infrastructure.database.treatment_mappers import (
    medication_to_domain,
    medication_to_orm,
    sync_items,
    treatment_to_domain,
    treatment_to_orm,
)


class SQLAlchemyMedicationRepository(MedicationRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._loaded: dict[int, tuple[Medication, MedicationORM, int]] = {}

    def _domain(self, row: MedicationORM) -> Medication:
        entity = medication_to_domain(row)
        self._loaded[id(entity)] = (entity, row, row.version)
        return entity

    async def get(self, medication_id: int) -> Medication | None:
        row = await self._session.get(MedicationORM, medication_id)
        return self._domain(row) if row is not None else None

    async def get_by_name(self, name: str) -> Medication | None:
        result = await self._session.execute(
            select(MedicationORM).where(MedicationORM.name == normalize_medication_name(name)),
        )
        row = result.scalar_one_or_none()
        return self._domain(row) if row is not None else None

    async def add(self, medication: Medication) -> None:
        row = medication_to_orm(medication)
        self._session.add(row)
        self._loaded[id(medication)] = (medication, row, medication.version)

    async def save(self, medication: Medication) -> None:
        loaded = self._loaded.get(id(medication))
        row = loaded[1] if loaded else await self._session.get(MedicationORM, medication.id)
        expected = loaded[2] if loaded else medication.version - 1
        if row is None or row.version != expected or medication.version < expected:
            raise StaleVersionError("stale version")
        row.display_name = medication.display_name
        row.active = medication.active
        row.notes = medication.notes
        row.updated_at = medication.updated_at
        row.version = medication.version
        self._loaded[id(medication)] = (medication, row, medication.version)

    async def list(self) -> list[Medication]:
        result = await self._session.execute(select(MedicationORM).order_by(MedicationORM.id))
        return [self._domain(row) for row in result.scalars().all()]


class SQLAlchemyTreatmentRepository(TreatmentRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._loaded: dict[int, tuple[Treatment, TreatmentORM, int]] = {}

    def _domain(self, row: TreatmentORM) -> Treatment:
        entity = treatment_to_domain(row)
        self._loaded[id(entity)] = (entity, row, row.version)
        return entity

    async def get(self, treatment_id: int) -> Treatment | None:
        result = await self._session.execute(
            select(TreatmentORM)
            .where(TreatmentORM.id == treatment_id)
            .options(selectinload(TreatmentORM.items))
        )
        row = result.scalar_one_or_none()
        return self._domain(row) if row is not None else None

    async def add(self, treatment: Treatment) -> None:
        row = treatment_to_orm(treatment)
        self._session.add(row)
        self._loaded[id(treatment)] = (treatment, row, treatment.version)

    async def save(self, treatment: Treatment) -> None:
        loaded = self._loaded.get(id(treatment))
        row: TreatmentORM | None
        if loaded:
            row = loaded[1]
        else:
            result = await self._session.execute(
                select(TreatmentORM)
                .where(TreatmentORM.id == treatment.id)
                .options(selectinload(TreatmentORM.items))
            )
            row = result.scalar_one_or_none()
        expected = loaded[2] if loaded else treatment.version - 1
        if row is None or row.version != expected or treatment.version < expected:
            raise StaleVersionError("stale version")
        row.administration_date = treatment.administration_date
        row.description = treatment.description
        row.veterinarian = treatment.veterinarian
        row.withdrawal_date = treatment.withdrawal_date
        row.updated_at = treatment.updated_at
        row.version = treatment.version
        sync_items(row, treatment)
        self._loaded[id(treatment)] = (treatment, row, treatment.version)

    async def delete(self, treatment_id: int) -> None:
        row = await self._session.get(TreatmentORM, treatment_id)
        if row is not None:
            await self._session.delete(row)

    async def list_by_cattle(
        self, cattle_id: int, *, offset: int = 0, limit: int = 200
    ) -> list[Treatment]:
        result = await self._session.execute(
            select(TreatmentORM)
            .where(TreatmentORM.cattle_id == cattle_id)
            .options(selectinload(TreatmentORM.items))
            .order_by(TreatmentORM.administration_date.desc(), TreatmentORM.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return [self._domain(row) for row in result.scalars().all()]

    async def count_by_cattle(self, cattle_id: int) -> int:
        result = await self._session.execute(
            select(func.count())
            .select_from(TreatmentORM)
            .where(TreatmentORM.cattle_id == cattle_id)
        )
        return int(result.scalar_one())


__all__ = ["SQLAlchemyMedicationRepository", "SQLAlchemyTreatmentRepository"]
