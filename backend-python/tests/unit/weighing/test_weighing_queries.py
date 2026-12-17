"""Unit tests for weighing query and calculation services.

These tests verify latest weight, history, performance, grouped summaries,
herd summary, matrix ordering and bounds, and XLSX result-model parity using
in-memory repositories.
"""

from __future__ import annotations

import zipfile
from dataclasses import replace
from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest.mock import AsyncMock
from xml.etree import ElementTree

import pytest

from bovis.application.weighing import (
    GetCattlePerformance,
    GetGroupedSummaries,
    GetHerdSummary,
    GetLatestWeight,
    GetWeighingHistory,
    GetWeightMatrix,
)
from bovis.domain.cattle import Breed, Cattle
from bovis.domain.errors import ValidationError
from bovis.domain.weighing import (
    MAX_MATRIX_DATES,
    MAX_MATRIX_ROWS,
    Weighing,
    build_weight_matrix,
    validate_matrix_dates,
)
from bovis.infrastructure.fakes import FakeUnitOfWork, FixedClock
from bovis.infrastructure.fakes.cattle import (
    InMemoryBreedRepository,
    InMemoryCattleRepository,
    InMemoryCattleStatusEventRepository,
)
from bovis.infrastructure.fakes.weighing import InMemoryWeighingRepository
from bovis.infrastructure.reporting.weight_comparison import build_weight_comparison_workbook


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(today=date(2026, 2, 1))


@pytest.fixture
def uow() -> FakeUnitOfWork:
    return FakeUnitOfWork()


@pytest.fixture
def weighing_repo(uow: FakeUnitOfWork) -> InMemoryWeighingRepository:
    repo = InMemoryWeighingRepository()
    uow.register_repository("weighings", repo)
    return repo


@pytest.fixture
def cattle_repo(uow: FakeUnitOfWork) -> InMemoryCattleRepository:
    repo = InMemoryCattleRepository()
    uow.register_repository("cattle", repo)
    return repo


@pytest.fixture
def breed_repo(uow: FakeUnitOfWork) -> InMemoryBreedRepository:
    repo = InMemoryBreedRepository()
    uow.register_repository("breeds", repo)
    return repo


@pytest.fixture
def event_repo(uow: FakeUnitOfWork) -> InMemoryCattleStatusEventRepository:
    repo = InMemoryCattleStatusEventRepository()
    uow.register_repository("status_events", repo)
    return repo


@pytest.fixture
async def measured_cattle(
    cattle_repo: InMemoryCattleRepository,
    event_repo: InMemoryCattleStatusEventRepository,
    breed_repo: InMemoryBreedRepository,
    clock: FixedClock,
) -> Cattle:
    breed = Breed(
        id=1,
        name="nelore",
        display_name="Nelore",
        created_at=clock.now(),
        updated_at=clock.now(),
    )
    await breed_repo.add(breed)
    breed_repo.commit()
    cattle, event = Cattle.register_directly(
        cattle_id=100,
        cattle_number="C001",
        breed_id=1,
        registration_date=date(2026, 1, 1),
        actor_id=10,
        event_id=300,
        created_at=clock.now(),
    )
    await cattle_repo.add(cattle)
    await event_repo.add(event)
    cattle_repo.commit()
    event_repo.commit()
    return cattle


def _weigh(
    repo: InMemoryWeighingRepository,
    weighing_id: int,
    cattle_id: int,
    recorded_date: date,
    weight: str,
    clock: FixedClock,
) -> Weighing:
    weighing = Weighing(
        id=weighing_id,
        cattle_id=cattle_id,
        weight=Decimal(weight),
        recorded_date=recorded_date,
        actor_id=10,
        created_at=clock.now(),
        updated_at=clock.now(),
        version=1,
    )
    return weighing


class TestLatestWeightAndHistory:
    """Latest-weight and history queries are ordered and bounded."""

    async def test_latest_weight_returns_most_recent(
        self,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        measured_cattle: Cattle,
        clock: FixedClock,
    ) -> None:
        await weighing_repo.add(_weigh(weighing_repo, 1, 100, date(2026, 1, 5), "300.00", clock))
        await weighing_repo.add(_weigh(weighing_repo, 2, 100, date(2026, 1, 20), "315.00", clock))
        handler = GetLatestWeight(weighing_repo, cattle_repo)
        latest = await handler(measured_cattle.id)
        assert latest is not None
        assert latest["weight"] == Decimal("315.00")

    async def test_latest_weight_is_none_without_weighings(
        self,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        measured_cattle: Cattle,
    ) -> None:
        handler = GetLatestWeight(weighing_repo, cattle_repo)
        assert await handler(measured_cattle.id) is None

    async def test_history_ordered_by_date(
        self,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        measured_cattle: Cattle,
        clock: FixedClock,
    ) -> None:
        await weighing_repo.add(_weigh(weighing_repo, 1, 100, date(2026, 1, 20), "315.00", clock))
        await weighing_repo.add(_weigh(weighing_repo, 2, 100, date(2026, 1, 5), "300.00", clock))
        handler = GetWeighingHistory(weighing_repo, cattle_repo)
        history = await handler(measured_cattle.id)
        assert [entry["recorded_date"] for entry in history] == [
            "2026-01-05",
            "2026-01-20",
        ]


class TestCattlePerformance:
    """Single-cattle performance uses the latest two weighings for GMD."""

    async def test_performance_with_two_weighings(
        self,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        measured_cattle: Cattle,
        clock: FixedClock,
    ) -> None:
        await weighing_repo.add(_weigh(weighing_repo, 1, 100, date(2026, 1, 5), "300.00", clock))
        await weighing_repo.add(_weigh(weighing_repo, 2, 100, date(2026, 1, 20), "315.00", clock))
        handler = GetCattlePerformance(weighing_repo, cattle_repo)
        result = await handler(measured_cattle.id)
        assert result["latest_weight"] == Decimal("315.00")
        assert result["gmd"] == Decimal("1.00")

    async def test_performance_with_missing_baseline(
        self,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        measured_cattle: Cattle,
        clock: FixedClock,
    ) -> None:
        await weighing_repo.add(_weigh(weighing_repo, 1, 100, date(2026, 1, 5), "300.00", clock))
        handler = GetCattlePerformance(weighing_repo, cattle_repo)
        result = await handler(measured_cattle.id)
        assert result["gmd"] is None
        assert result["latest_weight"] == Decimal("300.00")

    async def test_queries_use_bounded_ports_and_keep_complete_count(
        self, cattle_repo, measured_cattle, clock
    ) -> None:
        repo = AsyncMock()
        latest = _weigh(repo, 1, 100, date(2026, 1, 20), "315.00", clock)
        previous = _weigh(repo, 99, 100, date(2026, 1, 5), "300.00", clock)
        repo.get_latest_by_cattle.return_value = latest
        repo.list_latest_two_by_cattle.return_value = [latest, previous]
        repo.count_by_cattle.return_value = 500
        assert (await GetLatestWeight(repo, cattle_repo)(100))["id"] == 1
        result = await GetCattlePerformance(repo, cattle_repo)(100)
        assert result["measurement_count"] == 500
        assert result["previous_weight"] == Decimal("300.00")
        assert result["gmd"] == Decimal("1.00")
        repo.list_by_cattle.assert_not_awaited()
        repo.get_latest_by_cattle.assert_awaited_once_with(100)
        repo.list_latest_two_by_cattle.assert_awaited_once_with(100)
        repo.count_by_cattle.assert_awaited_once_with(100)

    async def test_performance_without_measurements(self, cattle_repo, measured_cattle) -> None:
        result = await GetCattlePerformance(InMemoryWeighingRepository(), cattle_repo)(100)
        assert result == {
            "cattle_id": 100,
            "measurement_count": 0,
            "latest_weight": None,
            "latest_date": None,
            "previous_weight": None,
            "gmd": None,
        }


class TestGroupedAndHerdSummaries:
    """Grouped and herd summaries are bounded and deterministic."""

    async def test_grouped_summary_counts_and_averages(
        self,
        weighing_repo: InMemoryWeighingRepository,
        measured_cattle: Cattle,
        clock: FixedClock,
    ) -> None:
        await weighing_repo.add(_weigh(weighing_repo, 1, 100, date(2026, 1, 5), "300.00", clock))
        await weighing_repo.add(_weigh(weighing_repo, 2, 100, date(2026, 1, 20), "310.00", clock))
        handler = GetGroupedSummaries(weighing_repo)
        result = await handler()
        summaries = result["items"]
        assert [entry["date"] for entry in summaries] == ["2026-01-20", "2026-01-05"]
        assert summaries[0]["count"] == 1
        assert summaries[0]["average_weight"] == Decimal("310.00")

    async def test_herd_summary_paginates(
        self,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        measured_cattle: Cattle,
        clock: FixedClock,
    ) -> None:
        await weighing_repo.add(_weigh(weighing_repo, 1, 100, date(2026, 1, 5), "300.00", clock))
        await weighing_repo.add(_weigh(weighing_repo, 2, 100, date(2026, 1, 20), "314.00", clock))
        handler = GetHerdSummary(weighing_repo, cattle_repo)
        page = await handler(page=1, size=10)
        assert page["total"] == 1
        assert page["items"][0]["gmd"] == Decimal("0.93")

    async def test_herd_summary_uses_only_requested_page(self, cattle_repo, clock) -> None:
        repo = AsyncMock()
        latest = _weigh(repo, 3, 10001, date(2026, 1, 20), "315.00", clock)
        previous = _weigh(repo, 2, 10001, date(2026, 1, 5), "300.00", clock)
        repo.herd_summary_page.return_value = ([(latest, previous)], 10001)
        result = await GetHerdSummary(repo, cattle_repo)(page=501, size=20)
        assert result == {
            "total": 10001,
            "page": 501,
            "size": 20,
            "items": [
                {
                    "cattle_id": 10001,
                    "latest_weight": Decimal("315.00"),
                    "latest_date": "2026-01-20",
                    "gmd": Decimal("1.00"),
                }
            ],
        }
        repo.herd_summary_page.assert_awaited_once_with(offset=10000, limit=20)
        repo.list_latest_per_cattle.assert_not_awaited()
        repo.list_previous_per_cattle.assert_not_awaited()

    async def test_fake_herd_pages_beyond_old_cap_and_honors_staged_changes(self, clock) -> None:
        repo = InMemoryWeighingRepository()
        for identifier in range(10002, 0, -1):
            await repo.add(_weigh(repo, identifier, identifier, date(2026, 1, 5), "300", clock))
        repo.commit()
        await repo.delete(10002)
        await repo.add(_weigh(repo, 20000, 10001, date(2026, 1, 20), "315", clock))
        items, total = await repo.herd_summary_page(offset=10000, limit=20)
        assert total == 10001
        assert [(latest.cattle_id, previous.id) for latest, previous in items] == [(10001, 10001)]
        assert await repo.herd_summary_page(offset=10001, limit=20) == ([], 10001)
        first, _ = await repo.herd_summary_page(offset=0, limit=2)
        assert [(latest.cattle_id, previous) for latest, previous in first] == [
            (1, None),
            (2, None),
        ]

    async def test_fake_recent_reads_honor_staged_deletes(self, clock) -> None:
        repo = InMemoryWeighingRepository()
        for identifier in [3, 1, 2]:
            await repo.add(_weigh(repo, identifier, 100, date(2026, 1, identifier), "300", clock))
        repo.commit()
        await repo.delete(3)
        assert (await repo.get_latest_by_cattle(100)).id == 2
        assert [w.id for w in await repo.list_latest_two_by_cattle(100)] == [2, 1]
        assert await repo.count_by_cattle(100) == 2


class TestMatrixValidation:
    """Matrix date validation rejects duplicates and enforces bounds."""

    def test_dates_are_sorted_regardless_of_input_order(self, clock: FixedClock) -> None:
        result = validate_matrix_dates(
            [date(2026, 1, 20), date(2026, 1, 5)],
            current_date=clock.current_date(),
        )
        assert result == [date(2026, 1, 5), date(2026, 1, 20)]

    def test_duplicate_dates_rejected(self, clock: FixedClock) -> None:
        with pytest.raises(ValidationError):
            validate_matrix_dates(
                [date(2026, 1, 5), date(2026, 1, 5)],
                current_date=clock.current_date(),
            )

    def test_future_dates_rejected(self) -> None:
        with pytest.raises(ValidationError):
            validate_matrix_dates(
                [date(2027, 1, 1)],
                current_date=date(2026, 2, 1),
            )

    def test_date_count_bound_rejected(self, clock: FixedClock) -> None:
        dates = [date(2026, 1, day) for day in range(1, MAX_MATRIX_DATES + 2)]
        with pytest.raises(ValidationError):
            validate_matrix_dates(dates, current_date=clock.current_date())


class TestWeightMatrix:
    """Matrix rows are deterministically ordered with calculated columns."""

    async def test_matrix_orders_dates_and_cattle(
        self,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        measured_cattle: Cattle,
        clock: FixedClock,
    ) -> None:
        await cattle_repo.add(replace(measured_cattle, id=90, cattle_number="Z009"))
        await weighing_repo.add(_weigh(weighing_repo, 1, 100, date(2026, 1, 5), "300.00", clock))
        await weighing_repo.add(_weigh(weighing_repo, 2, 100, date(2026, 1, 20), "315.00", clock))
        handler = GetWeightMatrix(weighing_repo, cattle_repo, clock)
        matrix = await handler(dates=[date(2026, 1, 20), date(2026, 1, 5)], cattle_ids=[100, 90])
        assert matrix.dates == (date(2026, 1, 5), date(2026, 1, 20))
        assert [(row.cattle_id, row.cattle_number) for row in matrix.rows] == [
            (90, "Z009"),
            (100, measured_cattle.cattle_number),
        ]
        row = matrix.rows[1]
        assert row.weights == (Decimal("300.00"), Decimal("315.00"))
        assert row.interval_gmds == (Decimal("1.00"),)
        assert row.average_gmd == Decimal("1.00")
        assert row.total_gain == Decimal("15.00")

    async def test_matrix_ignores_dates_without_measurements(
        self,
        weighing_repo: InMemoryWeighingRepository,
        cattle_repo: InMemoryCattleRepository,
        measured_cattle: Cattle,
        clock: FixedClock,
    ) -> None:
        await weighing_repo.add(_weigh(weighing_repo, 1, 100, date(2026, 1, 5), "300.00", clock))
        handler = GetWeightMatrix(weighing_repo, cattle_repo, clock)
        matrix = await handler(dates=[date(2026, 1, 5), date(2026, 1, 25)])
        row = matrix.rows[0]
        assert row.weights == (Decimal("300.00"), None)
        assert row.interval_gmds == (None,)
        assert row.average_gmd is None
        assert row.total_gain is None


class TestXlsxParity:
    """The XLSX export mirrors the matrix result model exactly."""

    def test_workbook_matches_matrix_result(self, clock: FixedClock) -> None:
        dates = [date(2026, 1, 5), date(2026, 1, 20)]
        weights = {
            (90, date(2026, 1, 5)): Decimal("250.00"),
            (90, date(2026, 1, 20)): Decimal("280.00"),
            (100, date(2026, 1, 5)): Decimal("300.00"),
            (100, date(2026, 1, 20)): Decimal("315.00"),
        }
        matrix = build_weight_matrix(
            cattle_labels={100: "C001", 90: "Z009"},
            dates=validate_matrix_dates(dates, current_date=clock.current_date()),
            weights=weights,
        )
        content = build_weight_comparison_workbook(matrix)

        with zipfile.ZipFile(BytesIO(content)) as archive:
            sheet = archive.read("xl/worksheets/sheet1.xml").decode()
        root = ElementTree.fromstring(sheet)
        namespace = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        rows = []
        for row in root.iterfind(".//s:row", namespace):
            values = []
            for cell in row.findall("s:c", namespace):
                if cell.get("t") == "inlineStr":
                    values.append(cell.findtext("s:is/s:t", namespaces=namespace))
                else:
                    values.append(Decimal(cell.findtext("s:v", namespaces=namespace)))
            rows.append(values)
        assert rows == [
            [
                "Cattle ID",
                "Cattle Number",
                "Weight 2026-01-05 (kg)",
                "Weight 2026-01-20 (kg)",
                "GMD interval (kg/day)",
                "Average GMD (kg/day)",
                "Total Gain (kg)",
            ],
            [90, "Z009", 250, 280, 2, 2, 30],
            [100, "C001", 300, 315, 1, 1, 15],
        ]

    def test_row_count_bound_applies(self, clock: FixedClock) -> None:
        labels = {index: f"C{index:03d}" for index in range(1, MAX_MATRIX_ROWS + 2)}
        result = build_weight_matrix(
            cattle_labels=labels,
            dates=[date(2026, 1, 5)],
            weights={},
        )
        assert len(result.rows) == MAX_MATRIX_ROWS
