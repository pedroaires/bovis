"""Unit tests for SQLAlchemy medication and treatment repositories.

These tests use mocked async sessions so they execute without PostgreSQL.
They verify staging behavior without independent commits and inspect compiled
SQL for deterministic reverse-chronological history ordering.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.infrastructure.database.models import Medication as MedicationORM
from bovis.infrastructure.database.models import Treatment as TreatmentORM
from bovis.infrastructure.database.models import TreatmentItem as TreatmentItemORM
from bovis.infrastructure.database.treatment_mappers import (
    medication_to_domain,
    treatment_to_domain,
)
from bovis.infrastructure.database.treatment_repositories import (
    SQLAlchemyMedicationRepository,
    SQLAlchemyTreatmentRepository,
)


def _compile(statement: object) -> str:
    """Compile a statement to PostgreSQL SQL text with literal values inlined."""
    return str(
        statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}),
    )


def _orm_medication() -> MedicationORM:
    return MedicationORM(
        id=5,
        name="ivermectin",
        display_name="Ivermectin",
        active=True,
        notes=None,
        created_at=datetime(2026, 1, 12, 9, 0),
        updated_at=datetime(2026, 1, 12, 9, 0),
        version=1,
    )


def _orm_treatment() -> TreatmentORM:
    return TreatmentORM(
        id=700,
        cattle_id=100,
        administration_date=date(2026, 1, 12),
        description="Quarterly parasite control",
        veterinarian="Dr. Smith",
        withdrawal_date=None,
        actor_id=10,
        created_at=datetime(2026, 1, 12, 9, 0),
        updated_at=datetime(2026, 1, 12, 9, 0),
        version=1,
        items=[
            TreatmentItemORM(
                id=1,
                treatment_id=700,
                medication_id=5,
                dosage=Decimal("12.500"),
                unit="mL",
                route="subcutaneous",
                notes=None,
                created_at=datetime(2026, 1, 12, 9, 0),
                updated_at=datetime(2026, 1, 12, 9, 0),
            ),
        ],
    )


class TestSQLAlchemyMedicationRepository:
    """Medication repositories stage through the session without committing."""

    async def test_add_stages_orm_medication(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        repo = SQLAlchemyMedicationRepository(session)
        medication = medication_to_domain(_orm_medication())
        await repo.add(medication)
        session.add.assert_called_once()
        staged = session.add.call_args.args[0]
        assert isinstance(staged, MedicationORM) and staged is not medication
        assert medication_to_domain(staged) == medication
        session.commit.assert_not_called()

    async def test_get_by_name_normalizes_before_query(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result_mock = MagicMock()
        result_mock.scalar_one_or_none.return_value = None
        session.execute.return_value = result_mock
        repo = SQLAlchemyMedicationRepository(session)

        await repo.get_by_name("  Ivermectin   MAX ")

        statement = session.execute.await_args.args[0]
        sql = _compile(statement)
        assert "'ivermectin max'" in sql


class TestSQLAlchemyTreatmentRepository:
    """Treatment repositories stage through the session without committing."""

    async def test_add_stages_orm_treatment_with_items(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        repo = SQLAlchemyTreatmentRepository(session)
        treatment = treatment_to_domain(_orm_treatment())
        await repo.add(treatment)
        session.add.assert_called_once()
        staged = session.add.call_args.args[0]
        assert isinstance(staged, TreatmentORM) and staged is not treatment
        assert all(isinstance(item, TreatmentItemORM) for item in staged.items)
        assert treatment_to_domain(staged) == treatment
        session.commit.assert_not_called()

    async def test_delete_stages_row_deletion(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        treatment = _orm_treatment()
        session.get.return_value = treatment
        repo = SQLAlchemyTreatmentRepository(session)
        await repo.delete(700)
        session.delete.assert_awaited_once_with(treatment)
        session.commit.assert_not_called()

    async def test_delete_missing_treatment_is_noop(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        session.get.return_value = None
        repo = SQLAlchemyTreatmentRepository(session)
        await repo.delete(999)
        session.delete.assert_not_awaited()

    async def test_history_orders_reverse_chronologically(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        result_mock = MagicMock()
        result_mock.scalars.return_value.all.return_value = []
        session.execute.return_value = result_mock
        repo = SQLAlchemyTreatmentRepository(session)

        await repo.list_by_cattle(100)

        statement = session.execute.await_args.args[0]
        sql = _compile(statement)
        assert "treatments.cattle_id" in sql
        assert "treatments.administration_date DESC" in sql
        assert "treatments.id DESC" in sql
