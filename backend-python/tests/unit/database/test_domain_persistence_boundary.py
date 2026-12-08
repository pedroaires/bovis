"""Real SQLAlchemy unit-of-work tests without PostgreSQL or an async driver.

The tiny async facade executes SQLite statements synchronously. It tests mapping,
identity retention and version predicates, not PostgreSQL locking/concurrency.
"""

import gc
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from bovis.domain.cattle import Cattle, CattleOrigin, CattleStatus, StaleVersionError
from bovis.domain.identity import RefreshSession, User
from bovis.domain.treatment import Medication, Treatment, TreatmentItem
from bovis.domain.weighing import Weighing
from bovis.infrastructure.database import models
from bovis.infrastructure.database.cattle_repositories import (
    SQLAlchemyCattleRepository,
    cattle_lock_query,
)
from bovis.infrastructure.database.identity_repositories import (
    SQLAlchemyRefreshSessionRepository,
    SQLAlchemyUserRepository,
)
from bovis.infrastructure.database.page_queries import SQLAlchemyPageReader
from bovis.infrastructure.database.treatment_repositories import (
    SQLAlchemyMedicationRepository,
    SQLAlchemyTreatmentRepository,
)
from bovis.infrastructure.database.weighing_repositories import SQLAlchemyWeighingRepository

NOW = datetime(2026, 1, 15)


class AsyncFacade:
    def __init__(self, session):
        self.sync = session
        self.commit = AsyncMock()

    async def get(self, model, identifier):
        return self.sync.get(model, identifier)

    async def execute(self, query):
        return self.sync.execute(query)

    async def scalar(self, query):
        return self.sync.scalar(query)

    def add(self, row):
        self.sync.add(row)


@pytest.fixture
def database():
    engine = create_engine("sqlite://")
    tables = [
        models.User.__table__,
        models.RefreshSession.__table__,
        models.Breed.__table__,
        models.Cattle.__table__,
        models.Weighing.__table__,
        models.Medication.__table__,
        models.Treatment.__table__,
        models.TreatmentItem.__table__,
    ]
    models.metadata.create_all(engine, tables=tables)
    with Session(engine, expire_on_commit=False) as sync:
        sync.add(
            models.Breed(
                id=1,
                name="nelore",
                display_name="Nelore",
                created_at=NOW,
                updated_at=NOW,
                version=1,
            )
        )
        sync.commit()
        yield AsyncFacade(sync)
    engine.dispose()


def cattle(identifier=1):
    return Cattle(
        id=identifier,
        cattle_number=f"C{identifier}",
        breed_id=1,
        origin=CattleOrigin.DIRECT_REGISTRATION,
        status=CattleStatus.ON_FARM,
        registration_date=NOW.date(),
        created_at=NOW,
        updated_at=NOW,
        version=1,
    )


async def test_cattle_is_detached_domain_and_save_is_explicit(database):
    repo = SQLAlchemyCattleRepository(database)
    await repo.add(cattle())
    database.sync.commit()
    loaded = await repo.get(1)
    assert type(loaded) is Cattle
    assert inspect(loaded, raiseerr=False) is None
    loaded.update_metadata(version=1, notes="corrected")
    database.sync.flush()
    assert database.sync.get(models.Cattle, 1).notes is None
    gc.collect()
    await repo.save(loaded)
    database.sync.flush()
    row = database.sync.get(models.Cattle, 1)
    assert row.notes == "corrected" and row.version == 2
    database.commit.assert_not_called()


async def test_archive_preserves_existing_version_semantics(database):
    repo = SQLAlchemyCattleRepository(database)
    await repo.add(cattle())
    database.sync.commit()
    loaded = await repo.get(1)
    loaded.archive(archived_at=NOW)
    await repo.save(loaded)
    database.sync.flush()
    assert database.sync.get(models.Cattle, 1).version == 1
    assert loaded.version == 1
    assert database.sync.get(models.Cattle, 1).archived_at == NOW


async def test_stale_detached_entity_does_not_overwrite_current_baseline(database):
    repo = SQLAlchemyCattleRepository(database)
    await repo.add(cattle())
    database.sync.commit()
    old = replace(await repo.get(1))
    current = await repo.get(1)
    current.update_metadata(version=1, notes="winner")
    await repo.save(current)
    database.sync.commit()
    old.update_metadata(version=1, notes="stale")
    with pytest.raises(StaleVersionError):
        await SQLAlchemyCattleRepository(database).save(old)
    assert database.sync.get(models.Cattle, 1).notes == "winner"


async def test_requery_does_not_replace_original_loaded_baseline(database):
    repo = SQLAlchemyCattleRepository(database)
    await repo.add(cattle())
    database.sync.commit()
    old = await repo.get(1)
    with Session(database.sync.bind) as other:
        row = other.get(models.Cattle, 1)
        row.notes, row.version = "winner", 2
        other.commit()
    await repo.lock_cattle([1])
    old.update_metadata(version=1, notes="stale")
    with pytest.raises(StaleVersionError):
        await repo.save(old)


async def test_flush_uses_original_sqlalchemy_version_predicate(database):
    repo = SQLAlchemyCattleRepository(database)
    await repo.add(cattle())
    database.sync.commit()
    loaded = await repo.get(1)
    with Session(database.sync.bind) as other:
        row = other.get(models.Cattle, 1)
        row.notes, row.version = "winner", 2
        other.commit()
    loaded.update_metadata(version=1, notes="stale")
    await repo.save(loaded)
    with pytest.raises(StaleDataError):
        database.sync.flush()
    database.sync.rollback()


async def test_user_multiple_domain_increments_are_supported(database):
    repo = SQLAlchemyUserRepository(database)
    await repo.add(
        User(
            id=1,
            email="a@example.com",
            normalized_email="a@example.com",
            display_name="A",
            password_hash="hash",
            created_at=NOW,
            updated_at=NOW,
        )
    )
    database.sync.commit()
    user = await repo.get(1)
    user.disable()
    user.update(display_name="B")
    await repo.save(user)
    database.sync.flush()
    row = database.sync.get(models.User, 1)
    assert type(user) is User
    assert row.version == 3 and not row.active and row.display_name == "B"


async def test_blank_user_name_update_and_reload_preserve_authentication(database):
    repo = SQLAlchemyUserRepository(database)
    await repo.add(
        User(
            id=1,
            email="a@example.com",
            normalized_email="a@example.com",
            display_name="A",
            password_hash="hash",
            created_at=NOW,
            updated_at=NOW,
        )
    )
    database.sync.commit()
    user = await repo.get(1)
    user.update(display_name="   ")
    await repo.save(user)
    database.sync.commit()
    restored = await SQLAlchemyUserRepository(database).get(1)
    assert restored.display_name == ""
    assert restored.can_login()
    assert restored.version == 2


async def test_weighing_and_medication_explicit_updates(database):
    weighing_repo = SQLAlchemyWeighingRepository(database)
    medication_repo = SQLAlchemyMedicationRepository(database)
    await weighing_repo.add(
        Weighing(
            id=1,
            cattle_id=1,
            weight=Decimal("300"),
            recorded_date=NOW.date(),
            actor_id=1,
            created_at=NOW,
            updated_at=NOW,
            version=1,
        )
    )
    await medication_repo.add(
        Medication(
            id=1,
            name="vaccine",
            display_name="Vaccine",
            created_at=NOW,
            updated_at=NOW,
        )
    )
    database.sync.commit()
    weighing = await weighing_repo.get(1)
    medication = await medication_repo.get(1)
    assert type(weighing) is Weighing and type(medication) is Medication
    weighing.update(version=1, weight=Decimal("320"))
    weighing.recorded_date = date(2026, 1, 14)
    medication.update(active=False)
    await weighing_repo.save(weighing)
    await medication_repo.save(medication)
    database.sync.flush()
    assert database.sync.get(models.Weighing, 1).weight == Decimal("320")
    assert database.sync.get(models.Weighing, 1).recorded_date == date(2026, 1, 14)
    assert not database.sync.get(models.Medication, 1).active
    stale = replace(weighing, version=2)
    with pytest.raises(StaleVersionError):
        await SQLAlchemyWeighingRepository(database).save(stale)


async def test_treatment_sync_retains_updates_adds_and_removes_items(database):
    repo = SQLAlchemyTreatmentRepository(database)

    def item(identifier):
        return TreatmentItem(
            id=identifier,
            treatment_id=1,
            medication_id=1,
            dosage=Decimal("1"),
            unit="ml",
            created_at=NOW,
            updated_at=NOW,
        )

    await repo.add(
        Treatment(
            id=1,
            cattle_id=1,
            administration_date=date(2026, 1, 15),
            description="Treatment",
            actor_id=1,
            created_at=NOW,
            updated_at=NOW,
            version=1,
            items=[item(1), item(2)],
        )
    )
    database.sync.commit()
    treatment = await repo.get(1)
    retained = database.sync.get(models.TreatmentItem, 1)
    treatment.items[0].dosage = Decimal("2")
    treatment.update(version=1, items=[treatment.items[0], item(3)])
    treatment.administration_date = date(2026, 1, 14)
    await repo.save(treatment)
    database.sync.flush()
    assert type(treatment) is Treatment
    assert type(treatment.items[0]) is TreatmentItem
    assert database.sync.get(models.TreatmentItem, 1) is retained
    assert retained.dosage == Decimal("2")
    assert database.sync.get(models.TreatmentItem, 2) is None
    assert database.sync.get(models.TreatmentItem, 3) is not None
    assert database.sync.get(models.Treatment, 1).version == 2
    assert database.sync.get(models.Treatment, 1).administration_date == date(2026, 1, 14)


async def test_refresh_session_update_and_public_projection_hide_secrets(database):
    repo = SQLAlchemyRefreshSessionRepository(database)
    await repo.add(
        RefreshSession(
            id=1,
            user_id=1,
            token_hash="secret",
            family_id="family",
            expires_at=NOW + timedelta(days=1),
            created_at=NOW,
        )
    )
    database.sync.flush()
    session = await repo.get(1)
    assert type(session) is RefreshSession
    session.revoke(rotated_at=NOW)
    await repo.save(session)
    database.sync.flush()
    assert database.sync.get(models.RefreshSession, 1).revoked
    users = SQLAlchemyUserRepository(database)
    await users.add(
        User(
            id=1,
            email="a@example.com",
            normalized_email="a@example.com",
            display_name="A",
            password_hash="secret",
            created_at=NOW,
            updated_at=NOW,
        )
    )
    database.sync.flush()
    rows, count = await SQLAlchemyPageReader(database).read_page(
        "users",
        offset=0,
        limit=10,
        cattle_id=None,
        filters={},
    )
    assert count == 1 and rows[0]["id"] == 1
    assert "password_hash" not in rows[0] and "normalized_email" not in rows[0]


def test_locks_are_sorted_refreshed_and_orm_has_no_business_methods():
    query = cattle_lock_query([3, 1, 3, 2])
    sql = str(
        query.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "IN (1, 2, 3)" in sql and "ORDER BY cattle.id" in sql
    assert "FOR UPDATE OF cattle" in sql
    assert query.get_execution_options()["populate_existing"]
    for mapper in models.Base.registry.mappers:
        assert not hasattr(mapper.class_, "public_dict")
        assert not hasattr(mapper.class_, "to_dict")
        assert not hasattr(mapper.class_, "update")
