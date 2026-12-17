"""Batch duplicate checks retain policy details without per-number reads."""

from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bovis.application.cattle_numbers import check_duplicate_numbers
from bovis.domain.cattle import Cattle, CattleOrigin, CattleStatus
from bovis.domain.cattle_numbers import DuplicateNumberConfirmationRequiredError
from bovis.infrastructure.fakes.cattle import InMemoryCattleRepository


async def test_duplicate_check_batches_all_numbers_and_preserves_exclusions() -> None:
    repo = AsyncMock()
    repo.list_operational_by_numbers.return_value = {
        "A1": [SimpleNamespace(id=9), SimpleNamespace(id=3), SimpleNamespace(id=1)],
        "B1": [SimpleNamespace(id=2)],
    }
    details = await check_duplicate_numbers(
        repo, ["B1", "A1", "A1", "C1"], confirmed=True, exclude_ids=[9, 2]
    )
    assert details == [
        {"cattle_number": "A1", "cattle_ids": [1, 3], "item_indexes": [1, 2]}
    ]
    repo.list_operational_by_numbers.assert_awaited_once_with(["A1", "B1", "C1"])
    repo.list_operational_by_number.assert_not_awaited()


async def test_batch_repetitions_require_confirmation_without_database_matches() -> None:
    repo = AsyncMock()
    repo.list_operational_by_numbers.return_value = {}
    with pytest.raises(DuplicateNumberConfirmationRequiredError) as error:
        await check_duplicate_numbers(repo, ["A1", "A1"], confirmed=False)
    assert error.value.errors == [
        {"cattle_number": "A1", "cattle_ids": [], "item_indexes": [0, 1]}
    ]


async def test_fake_batch_filters_operational_state_and_reads_staged_changes() -> None:
    repo = InMemoryCattleRepository()
    now = datetime(2026, 1, 1)
    for identifier, number, status, archived in [
        (5, "A1", CattleStatus.ON_FARM, None),
        (2, "A1", CattleStatus.ON_FARM, None),
        (3, "A1", CattleStatus.SOLD, None),
        (4, "A1", CattleStatus.ON_FARM, now),
        (6, "B1", CattleStatus.ON_FARM, None),
    ]:
        await repo.add(Cattle(
            id=identifier, cattle_number=number, breed_id=1,
            origin=CattleOrigin.DIRECT_REGISTRATION, registration_date=date(2026, 1, 1),
            status=status, archived_at=archived, created_at=now, updated_at=now, version=1,
        ))
    repo.commit()
    cattle = await repo.get(5)
    cattle.status = CattleStatus.SOLD
    await repo.save(cattle)
    grouped = await repo.list_operational_by_numbers([" A1 ", "A1"])
    assert {number: [c.id for c in records] for number, records in grouped.items()} == {"A1": [2]}
    grouped["A1"][0].status = CattleStatus.SOLD
    assert (await repo.get(2)).status == CattleStatus.ON_FARM
