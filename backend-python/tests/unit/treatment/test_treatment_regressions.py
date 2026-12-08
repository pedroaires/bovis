"""Regression coverage for validation, persistence intent, history, and rollback."""

import json
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.context import CommandContext
from bovis.application.snapshots import audit_snapshot
from bovis.application.treatment import (
    CreateMedication,
    CreateTreatment,
    DeleteTreatment,
    GetTreatmentHistory,
    UpdateMedication,
    UpdateTreatment,
)
from bovis.domain.cattle import Cattle, CattleStatus, CattleStatusEvent, StaleVersionError
from bovis.domain.errors import ValidationError
from bovis.domain.lifecycle import LifecycleDateConflictError
from bovis.domain.treatment import Medication, Treatment, TreatmentItem, normalize_dosage
from bovis.infrastructure.adapters.audit import SQLAlchemyAuditStore
from bovis.infrastructure.database.models import Treatment as TreatmentORM
from bovis.infrastructure.database.models import TreatmentItem as ItemORM
from bovis.infrastructure.database.treatment_repositories import SQLAlchemyTreatmentRepository
from bovis.infrastructure.database.unit_of_work import SQLAlchemyUnitOfWork
from bovis.infrastructure.fakes import DeterministicIdentifier, FakeUnitOfWork, FixedClock
from bovis.infrastructure.fakes.audit import RecordingAuditStore
from bovis.infrastructure.fakes.cattle import (
    InMemoryCattleRepository,
    InMemoryCattleStatusEventRepository,
)
from bovis.infrastructure.fakes.treatment import (
    InMemoryMedicationRepository,
    InMemoryTreatmentRepository,
)

NOW = datetime(2026, 1, 15, 12)
BEFORE = datetime(2026, 1, 12, 9)
CONTEXT = CommandContext(actor_id=10, request_id="treatment-regression")


def item(item_id=1, treatment_id=700):
    return TreatmentItem(
        id=item_id,
        treatment_id=treatment_id,
        medication_id=5,
        dosage=Decimal("1.250"),
        unit="mL",
        created_at=BEFORE,
        updated_at=BEFORE,
    )


def treatment(treatment_id=700):
    return Treatment(
        id=treatment_id,
        cattle_id=100,
        administration_date=date(2026, 1, 12),
        description="Original",
        actor_id=10,
        created_at=BEFORE,
        updated_at=BEFORE,
        version=1,
        items=[item(treatment_id=treatment_id)],
    )


@pytest.fixture
async def harness():
    uow = FakeUnitOfWork()
    treatments = InMemoryTreatmentRepository()
    medications = InMemoryMedicationRepository()
    cattle = InMemoryCattleRepository()
    events = InMemoryCattleStatusEventRepository()
    audit = RecordingAuditStore()
    for name, repo in (
        ("treatments", treatments),
        ("medications", medications),
        ("audit", audit),
    ):
        uow.register_repository(name, repo)
    await medications.add(
        Medication(
            id=5,
            name="ivermectin",
            display_name="Ivermectin",
            created_at=BEFORE,
            updated_at=BEFORE,
        )
    )
    await treatments.add(treatment())
    animal, event = Cattle.register_directly(
        cattle_id=100,
        cattle_number="A1",
        breed_id=1,
        registration_date=date(2026, 1, 10),
        actor_id=10,
        event_id=300,
        created_at=BEFORE,
    )
    await cattle.add(animal)
    await events.add(event)
    await uow.commit()
    uow.committed = False
    return uow, treatments, medications, cattle, events, audit


def updater(h):
    _, treatments, medications, _, events, audit = h
    return UpdateTreatment(
        treatments,
        medications,
        events,
        DeterministicIdentifier(start=900),
        FixedClock(today=NOW.date(), current_datetime=NOW),
        audit,
    )


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "0.0001", "10000000"])
def test_dosage_rejects_non_finite_unrepresentable_or_rounded_zero(value):
    with pytest.raises(ValidationError):
        normalize_dosage(Decimal(value))


def test_domain_failed_correction_does_not_partially_mutate():
    entry = treatment()
    prior = audit_snapshot(entry)
    with pytest.raises(ValidationError):
        entry.update(version=1, description="Changed", items=[])
    assert audit_snapshot(entry) == prior


async def test_empty_replacement_rejected_without_mutation(harness):
    _, treatments, _, _, _, audit = harness
    prior = audit_snapshot(await treatments.get(700))
    with pytest.raises(ValidationError):
        await updater(harness)(
            CONTEXT, treatment_id=700, version=1, description="Changed", items=[]
        )
    assert audit_snapshot(await treatments.get(700)) == prior
    assert not audit.staged


async def test_update_advances_timestamp_and_captures_old_items(harness):
    _, treatments, _, _, _, audit = harness
    result = await updater(harness)(
        CONTEXT,
        treatment_id=700,
        version=1,
        items=[{"medication_id": 5, "dosage": Decimal("2"), "unit": "mL"}],
    )
    assert result.updated_at == NOW
    assert result.version == 2
    assert audit.staged[0].prior_state["items"][0]["dosage"] == Decimal("1.250")
    assert audit.staged[0].new_state["items"][0]["dosage"] == Decimal("2.000")
    assert (await treatments.get(700)).items[0].dosage == Decimal("2.000")


@pytest.mark.parametrize("command", ["update", "delete", "create", "medication"])
async def test_audit_failure_rolls_back_all_staged_business_changes(harness, command):
    uow, treatments, medications, cattle, events, audit = harness
    old_treatment = audit_snapshot(await treatments.get(700))
    old_medication = audit_snapshot(await medications.get(5))
    original_append = audit.append

    async def fail_after_staging(event):
        await original_append(event)
        raise RuntimeError("audit unavailable")

    audit.append = fail_after_staging
    try:
        if command == "update":
            await updater(harness)(CONTEXT, treatment_id=700, version=1, description="Changed")
        elif command == "delete":
            await DeleteTreatment(treatments, FixedClock(NOW.date()), audit)(
                CONTEXT,
                treatment_id=700,
                reason="Wrong animal",
            )
        elif command == "medication":
            await UpdateMedication(medications, FixedClock(NOW.date()), audit)(
                CONTEXT,
                medication_id=5,
                active=False,
            )
        else:
            await CreateTreatment(
                treatments,
                medications,
                cattle,
                events,
                DeterministicIdentifier(900),
                FixedClock(NOW.date()),
                audit,
            )(
                CONTEXT,
                cattle_id=100,
                administration_date=NOW.date(),
                description="New",
                items=[{"medication_id": 5, "dosage": Decimal("1"), "unit": "mL"}],
            )
    except RuntimeError:
        await uow.rollback()
    else:
        pytest.fail("Expected audit failure")
    assert uow.rolled_back and not uow.committed
    assert audit_snapshot(await treatments.get(700)) == old_treatment
    assert audit_snapshot(await medications.get(5)) == old_medication
    assert len(treatments.committed) == 1
    assert not audit.staged and not audit.committed


async def test_medication_audit_captures_prior_state_and_timestamp(harness):
    _, _, medications, _, _, audit = harness
    result = await UpdateMedication(
        medications,
        FixedClock(today=NOW.date(), current_datetime=NOW),
        audit,
    )(CONTEXT, medication_id=5, active=False)
    assert result.updated_at == NOW
    assert audit.staged[0].prior_state["active"] is True
    assert audit.staged[0].new_state["active"] is False


async def test_history_paginates_all_records_with_stable_tie_break(harness):
    _, treatments, _, cattle, _, _ = harness
    await treatments.add(treatment(701))
    await treatments.add(treatment(702))
    query = GetTreatmentHistory(treatments, cattle, limit=2)
    first = await query(100, page=1, size=2)
    second = await query(100, page=2, size=2)
    assert first["total"] == second["total"] == 3
    assert [row["id"] for row in first["items"]] == [702, 701]
    assert [row["id"] for row in second["items"]] == [700]
    with pytest.raises(ValidationError):
        await query(100, page=0, size=2)
    capped = await query(100, page=1, size=3)
    assert capped["size"] == 2
    assert len(capped["items"]) == 2


async def test_orm_item_replacement_uses_mapped_items():
    session = AsyncMock(spec=AsyncSession)
    repo = SQLAlchemyTreatmentRepository(session)
    orm = TreatmentORM(
        id=700,
        cattle_id=100,
        administration_date=NOW.date(),
        description="Original",
        actor_id=10,
        created_at=BEFORE,
        updated_at=BEFORE,
        version=1,
        items=[
            ItemORM(
                id=1,
                treatment_id=700,
                medication_id=5,
                dosage=Decimal("1"),
                unit="mL",
                created_at=BEFORE,
                updated_at=BEFORE,
            )
        ],
    )
    result = MagicMock()
    result.scalar_one_or_none.return_value = orm
    session.execute.return_value = result
    entity = await repo.get(700)
    assert isinstance(entity, Treatment)
    entity.update(version=1, items=[item(900)])
    await repo.save(entity)
    assert [entry.id for entry in orm.items] == [900]
    assert isinstance(orm.items[0], ItemORM)
    assert orm.items[0].dosage == Decimal("1.250")
    assert isinstance(entity.items[0], TreatmentItem)
    assert orm.version == 2
    session.commit.assert_not_called()


async def test_detail_eager_loads_items():
    session = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result
    await SQLAlchemyTreatmentRepository(session).get(700)
    statement = session.execute.await_args.args[0]
    assert statement._with_options
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "treatments.id =" in sql


def test_orm_treatment_has_optimistic_version_mapping_and_ordered_items():
    mapper = inspect(TreatmentORM)
    assert mapper.version_id_col is TreatmentORM.__table__.c.version
    assert mapper.relationships["items"].order_by


@pytest.mark.parametrize("status", [CattleStatus.SOLD, CattleStatus.DEAD, CattleStatus.REMOVED])
async def test_backdated_entry_allowed_for_inactive_archived_cattle(harness, status):
    _, treatments, medications, cattle, events, audit = harness
    animal = await cattle.get(100)
    animal.status = status
    animal.archived_at = NOW
    await cattle.save(animal)
    await events.add(
        CattleStatusEvent(
            id=301,
            cattle_id=100,
            new_status=status,
            effective_date=date(2026, 1, 14),
            actor_id=10,
            created_at=NOW,
            previous_status=CattleStatus.ON_FARM,
        )
    )
    handler = CreateTreatment(
        treatments,
        medications,
        cattle,
        events,
        DeterministicIdentifier(900),
        FixedClock(NOW.date()),
        audit,
    )
    result = await handler(
        CONTEXT,
        cattle_id=100,
        administration_date=date(2026, 1, 13),
        description="Historical",
        items=[{"medication_id": 5, "dosage": 1, "unit": "mL"}],
    )
    assert result.administration_date == date(2026, 1, 13)


async def test_stale_correction_keeps_every_field_and_audit_unchanged(harness):
    _, treatments, _, _, _, audit = harness
    prior = audit_snapshot(await treatments.get(700))
    with pytest.raises(StaleVersionError):
        await updater(harness)(
            CONTEXT,
            treatment_id=700,
            version=0,
            description="Changed",
            items=[{"medication_id": 5, "dosage": 2, "unit": "mL"}],
        )
    assert audit_snapshot(await treatments.get(700)) == prior
    assert not audit.staged


async def test_audit_adapter_stores_json_serializable_dosage(harness):
    _, _, _, _, _, audit = harness
    await updater(harness)(CONTEXT, treatment_id=700, version=1, description="Changed")
    session = AsyncMock(spec=AsyncSession)
    await SQLAlchemyAuditStore(session).append(audit.staged[0])
    event = session.add.call_args.args[0]
    json.dumps(event.prior_state)
    json.dumps(event.new_state)
    assert Decimal(event.prior_state["items"][0]["dosage"]) == Decimal("1.250")


async def test_dependency_rolls_back_and_propagates_handler_failure(monkeypatch):
    from bovis.api import dependencies

    session = AsyncMock(spec=AsyncSession)
    factory = MagicMock(return_value=session)
    monkeypatch.setattr(
        SQLAlchemyUnitOfWork,
        "create_session_factory",
        staticmethod(lambda _: factory),
    )
    dependency = dependencies.get_uow(MagicMock())
    await anext(dependency)
    with pytest.raises(ValidationError):
        await dependency.athrow(ValidationError("invalid item"))
    session.commit.assert_not_awaited()
    session.rollback.assert_awaited_once()
    session.close.assert_awaited_once()


async def test_commit_failure_rolls_back_and_always_closes_session():
    session = AsyncMock(spec=AsyncSession)
    session.commit.side_effect = RuntimeError("commit failed")
    with pytest.raises(RuntimeError, match="commit failed"):
        async with SQLAlchemyUnitOfWork(MagicMock(return_value=session)):
            pass
    session.rollback.assert_awaited_once()
    session.close.assert_awaited_once()


async def test_stale_database_update_maps_to_conflict():
    from sqlalchemy.orm.exc import StaleDataError

    session = AsyncMock(spec=AsyncSession)
    session.commit.side_effect = StaleDataError("concurrent update")
    with pytest.raises(StaleVersionError):
        async with SQLAlchemyUnitOfWork(MagicMock(return_value=session)):
            pass
    session.rollback.assert_awaited_once()
    session.close.assert_awaited_once()


async def test_handler_replaces_real_orm_relationship_without_domain_objects(harness):
    from sqlalchemy.orm.attributes import set_committed_value

    _, _, medications, _, events, audit = harness
    original_item = ItemORM(
        **{**vars(item()), "dosage": Decimal("1.250")},
    )
    orm = TreatmentORM(
        id=700,
        cattle_id=100,
        administration_date=date(2026, 1, 12),
        description="Original",
        actor_id=10,
        created_at=BEFORE,
        updated_at=BEFORE,
        version=1,
        items=[original_item],
    )
    set_committed_value(orm, "items", [original_item])
    session = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    result.scalar_one_or_none.return_value = orm
    session.execute.return_value = result
    handler = UpdateTreatment(
        SQLAlchemyTreatmentRepository(session),
        medications,
        events,
        DeterministicIdentifier(900),
        FixedClock(today=NOW.date(), current_datetime=NOW),
        audit,
    )
    await handler(
        CONTEXT,
        treatment_id=700,
        version=1,
        description="Corrected",
        items=[{"medication_id": 5, "dosage": Decimal("2"), "unit": "mL"}],
    )
    assert isinstance(orm.items[0], ItemORM)
    assert orm.items[0].id == 900
    assert orm.version == 2
    assert original_item in inspect(orm).attrs["items"].history.deleted
    assert audit.staged[0].prior_state["items"][0]["id"] == 1
    session.commit.assert_not_awaited()


async def test_history_query_bounds_and_eager_loading_without_database():
    session = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    result.scalars.return_value.all.return_value = []
    session.execute.return_value = result
    await SQLAlchemyTreatmentRepository(session).list_by_cattle(100, offset=2, limit=2)
    query = session.execute.await_args.args[0]
    sql = str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "ORDER BY treatments.administration_date DESC, treatments.id DESC" in sql
    assert "LIMIT 2 OFFSET 2" in sql
    assert query._with_options


@pytest.mark.parametrize(
    "bad",
    [
        {"medication_id": 5, "dosage": Decimal("0"), "unit": "mL"},
        {"medication_id": 5, "dosage": Decimal("-1"), "unit": "mL"},
        {"medication_id": 5, "dosage": Decimal("1"), "unit": " "},
        {"medication_id": 5, "dosage": Decimal("1"), "unit": None},
        {"medication_id": 5, "dosage": None, "unit": "mL"},
        {"medication_id": 5, "dosage": "invalid", "unit": "mL"},
        {"medication_id": 5, "unit": "mL"},
    ],
)
async def test_invalid_second_item_rejects_entire_correction(harness, bad):
    _, treatments, _, _, _, audit = harness
    old = audit_snapshot(await treatments.get(700))
    with pytest.raises(ValidationError):
        await updater(harness)(
            CONTEXT,
            treatment_id=700,
            version=1,
            description="Must not change",
            items=[{"medication_id": 5, "dosage": 1, "unit": "mL"}, bad],
        )
    assert audit_snapshot(await treatments.get(700)) == old
    assert not audit.staged


@pytest.mark.parametrize("target", [date(2026, 1, 16), date(2026, 1, 9)])
async def test_invalid_correction_date_preserves_every_field(harness, target):
    _, treatments, _, _, _, audit = harness
    old = audit_snapshot(await treatments.get(700))
    with pytest.raises((ValidationError, LifecycleDateConflictError)):
        await updater(harness)(
            CONTEXT,
            treatment_id=700,
            version=1,
            administration_date=target,
            description="Must not change",
        )
    assert audit_snapshot(await treatments.get(700)) == old
    assert not audit.staged


@pytest.mark.parametrize("operation", ["create", "update", "delete"])
async def test_command_success_commits_business_and_audit_together(harness, operation):
    uow, treatments, medications, cattle, events, audit = harness
    if operation == "create":
        await CreateTreatment(
            treatments,
            medications,
            cattle,
            events,
            DeterministicIdentifier(900),
            FixedClock(NOW.date()),
            audit,
        )(
            CONTEXT,
            cattle_id=100,
            administration_date=NOW.date(),
            description="New",
            items=[{"medication_id": 5, "dosage": 1, "unit": "mL"}],
        )
    elif operation == "update":
        await updater(harness)(CONTEXT, treatment_id=700, version=1, description="Changed")
    else:
        await DeleteTreatment(treatments, FixedClock(NOW.date()), audit)(
            CONTEXT,
            treatment_id=700,
            reason="Wrong animal",
        )
    await uow.commit()
    assert uow.committed and not uow.rolled_back
    assert len(audit.committed) == 1
    if operation == "delete":
        assert not treatments.committed
        assert audit.committed[0].prior_state["items"][0]["dosage"] == Decimal("1.250")
        assert audit.committed[0].reason == "Wrong animal"
    elif operation == "update":
        assert treatments.committed[700].version == 2
    else:
        assert len(treatments.committed) == 2


async def test_medication_creation_rollback_discards_catalog_and_audit(harness):
    uow, _, medications, _, _, audit = harness
    await CreateMedication(
        medications,
        DeterministicIdentifier(900),
        FixedClock(NOW.date()),
        audit,
    )(CONTEXT, name="New medicine", display_name="New Medicine")
    await uow.rollback()
    assert len(medications.committed) == 1
    assert not audit.staged and not audit.committed


async def test_weighing_history_is_unchanged_by_all_treatment_commands(harness):
    from bovis.domain.weighing import Weighing
    from bovis.infrastructure.fakes.weighing import InMemoryWeighingRepository

    uow, treatments, medications, cattle, events, audit = harness
    weighings = InMemoryWeighingRepository()
    await weighings.add(
        Weighing(
            id=111,
            cattle_id=100,
            weight=Decimal("350"),
            recorded_date=date(2026, 1, 12),
            actor_id=10,
            created_at=BEFORE,
            updated_at=BEFORE,
            version=1,
        )
    )
    weighings.commit()
    uow.register_repository("weighings", weighings)
    old = audit_snapshot(await weighings.get(111))
    await CreateTreatment(
        treatments,
        medications,
        cattle,
        events,
        DeterministicIdentifier(900),
        FixedClock(NOW.date()),
        audit,
    )(
        CONTEXT,
        cattle_id=100,
        administration_date=NOW.date(),
        description="New",
        items=[{"medication_id": 5, "dosage": 1, "unit": "mL"}],
    )
    await updater(harness)(CONTEXT, treatment_id=700, version=1, description="Changed")
    await DeleteTreatment(treatments, FixedClock(NOW.date()), audit)(
        CONTEXT,
        treatment_id=700,
        reason="Wrong animal",
    )
    await uow.commit()
    assert audit_snapshot(await weighings.get(111)) == old
    assert len(weighings.committed) == 1
    assert not weighings.staged and not weighings.staged_deletes


@pytest.mark.parametrize("payload", [{}, {"items": []}])
async def test_route_missing_or_empty_items_is_business_400_without_http(harness, payload):
    from bovis.api.dependencies import map_domain_error_to_http
    from bovis.api.routers.treatment import create_treatment
    from bovis.api.schemas.treatment import TreatmentCreateRequest

    _, treatments, medications, cattle, events, audit = harness
    request = TreatmentCreateRequest.model_validate(
        {
            "cattleId": 100,
            "administrationDate": "2026-01-12",
            "description": "Empty",
            **payload,
        }
    )
    with pytest.raises(ValidationError) as error:
        await create_treatment(
            request,
            CONTEXT,
            CreateTreatment(
                treatments,
                medications,
                cattle,
                events,
                DeterministicIdentifier(900),
                FixedClock(NOW.date()),
                audit,
            ),
        )
    assert map_domain_error_to_http(error.value).status_code == 400
    assert len(treatments.committed) == 1
    assert not audit.staged


async def test_request_id_propagates_into_command_context_without_http():
    from starlette.requests import Request

    from bovis.api.dependencies import get_command_context

    request = Request({"type": "http", "state": {"request_id": "real-request-id"}})
    context = await get_command_context(request, MagicMock(id=10))
    assert context == CommandContext(actor_id=10, request_id="real-request-id")


async def test_disabled_account_cannot_authorize_treatment_commands():
    from fastapi.security import HTTPAuthorizationCredentials

    from bovis.api.dependencies import get_current_user
    from bovis.domain.identity import AuthenticationError
    from bovis.infrastructure.database.models import User as UserORM

    token_service = MagicMock()
    token_service.decode_access_token.return_value = {"sub": "10"}
    user = UserORM(
        id=10,
        email="disabled@example.com",
        normalized_email="disabled@example.com",
        display_name="Disabled",
        password_hash="hashed:password",
        is_admin=False,
        active=False,
        version=1,
        created_at=BEFORE,
        updated_at=BEFORE,
    )
    session = AsyncMock(spec=AsyncSession)
    session.get.return_value = user
    uow = MagicMock(session=session)
    with pytest.raises(AuthenticationError):
        await get_current_user(
            HTTPAuthorizationCredentials(scheme="Bearer", credentials="token"),
            token_service,
            uow,
        )


def test_documented_requests_validate_against_api_schemas():
    import re
    from pathlib import Path

    from bovis.api.schemas.treatment import (
        MedicationCreateRequest,
        TreatmentCreateRequest,
        TreatmentDeleteRequest,
        TreatmentUpdateRequest,
    )

    document = Path("docs/treatments.md").read_text()
    examples = re.findall(r"```json\n(.*?)\n```", document, re.DOTALL)
    models = [
        MedicationCreateRequest,
        TreatmentCreateRequest,
        TreatmentUpdateRequest,
        TreatmentDeleteRequest,
    ]
    assert len(examples) == len(models)
    for model, example in zip(models, examples, strict=True):
        model.model_validate_json(example)
