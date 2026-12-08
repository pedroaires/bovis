from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from bovis.application.cattle import RegisterCattleDirectly
from bovis.application.context import CommandContext
from bovis.domain.cattle import Breed, Cattle, CattleStatus
from bovis.domain.errors import DomainError
from bovis.infrastructure.fakes import DeterministicIdentifier, FixedClock
from bovis.infrastructure.fakes.audit import RecordingAuditStore
from bovis.infrastructure.fakes.cattle import (
    InMemoryBreedRepository,
    InMemoryCattleRepository,
    InMemoryCattleStatusEventRepository,
)

NOW = datetime(2026, 12, 8, tzinfo=UTC)
CONTEXT = CommandContext(actor_id=1, request_id="duplicate-test")


async def setup_registration():
    breeds, cattle, events, audit = (
        InMemoryBreedRepository(),
        InMemoryCattleRepository(),
        InMemoryCattleStatusEventRepository(),
        RecordingAuditStore(),
    )
    await breeds.add(Breed(1, "angus", "Angus", NOW, NOW))
    first, _ = Cattle.register_directly(
        cattle_id=1,
        cattle_number="A1",
        breed_id=1,
        registration_date=date(2026, 12, 1),
        actor_id=1,
        event_id=10,
        created_at=NOW,
    )
    for record in (first, replace(first, id=2)):
        await cattle.add(record)
    cattle.commit()
    handler = RegisterCattleDirectly(
        breeds,
        cattle,
        events,
        DeterministicIdentifier(100),
        FixedClock(NOW.date(), NOW),
        audit,
    )
    return handler, cattle, events, audit


async def register(handler, **kwargs):
    return await handler(
        CONTEXT,
        cattle_number=" A1 ",
        breed_id=1,
        registration_date=date(2026, 12, 2),
        **kwargs,
    )


@pytest.mark.parametrize("kwargs", [{}, {"confirm_duplicate_numbers": False}])
async def test_duplicate_warning_reports_all_matches_without_writes(kwargs):
    handler, cattle, events, audit = await setup_registration()
    with pytest.raises(DomainError) as error:
        await register(handler, **kwargs)
    assert error.value.code == "DUPLICATE_CATTLE_NUMBER_CONFIRMATION_REQUIRED"
    assert error.value.errors == [
        {
            "cattle_number": "A1",
            "cattle_ids": [1, 2],
            "item_indexes": [0],
        }
    ]
    assert not cattle.staged and not events.staged and not audit.staged


async def test_confirmation_preserves_ids_and_audits_all_matches():
    handler, cattle, events, audit = await setup_registration()
    result = await register(handler, confirm_duplicate_numbers=True)
    assert result.id not in {1, 2} and result.cattle_number == "A1"
    details = audit.staged[0].new_state["duplicate_number_confirmation"]
    assert details["confirmed"] is True
    assert details["duplicates"][0]["cattle_ids"] == [1, 2]
    cattle.commit()
    matches = await cattle.search(cattle_number="A1", status=CattleStatus.ON_FARM)
    assert [c.id for c in matches] == [1, 2, result.id]


async def test_inactive_matches_do_not_require_confirmation():
    handler, cattle, events, audit = await setup_registration()
    first = await cattle.get(1)
    first.sell(updated_at=NOW)
    await cattle.save(first)
    second = await cattle.get(2)
    second.archive(archived_at=NOW)
    await cattle.save(second)
    result = await register(handler)
    assert result.status == CattleStatus.ON_FARM
    assert "duplicate_number_confirmation" not in audit.staged[0].new_state


async def test_confirmation_does_not_override_future_registration():
    handler, cattle, events, audit = await setup_registration()
    with pytest.raises(DomainError):
        await handler(
            CONTEXT,
            cattle_number="A1",
            breed_id=1,
            registration_date=date(2027, 1, 1),
            confirm_duplicate_numbers=True,
        )
    assert not cattle.staged and not events.staged and not audit.staged
