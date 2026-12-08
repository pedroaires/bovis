"""Unit tests for weighing query and calculation services.

These tests verify latest weight, history, performance, grouped summaries,
herd summary, matrix ordering and bounds, and XLSX result-model parity using
in-memory repositories.
"""

from __future__ import annotations

import zipfile
from datetime import date
from decimal import Decimal
from io import BytesIO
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
    cattle = Cattle.register_directly(
        cattle_id=100,
        cattle_number="C001",
        breed_id=1,
        registration_date=date(2026, 1, 1),
        actor_id=10,
        event_id=300,
        created_at=clock.now(),
    )
    await cattle_repo.add(cattle)
    await event_repo.add(cattle.status_events[0])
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
        await weighing_repo.add(_weigh(weighing_repo, 1, 100, date(2026, 1, 5), "300.00", clock))
        await weighing_repo.add(_weigh(weighing_repo, 2, 100, date(2026, 1, 20), "315.00", clock))
        handler = GetWeightMatrix(weighing_repo, cattle_repo, clock)
        matrix = await handler(dates=[date(2026, 1, 20), date(2026, 1, 5)])
        assert matrix.dates == (date(2026, 1, 5), date(2026, 1, 20))
        assert len(matrix.rows) == 1
        row = matrix.rows[0]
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
            (100, date(2026, 1, 5)): Decimal("300.00"),
            (100, date(2026, 1, 20)): Decimal("315.00"),
        }
        matrix = build_weight_matrix(
            cattle_labels={100: "C001"},
            dates=validate_matrix_dates(dates, current_date=clock.current_date()),
            weights=weights,
        )
        content = build_weight_comparison_workbook(matrix)

        with zipfile.ZipFile(BytesIO(content)) as archive:
            sheet = archive.read("xl/worksheets/sheet1.xml").decode()
        root = ElementTree.fromstring(sheet)
        namespace = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        text_cells = [element.text for element in root.iterfind(".//s:is/s:t", namespace)]
        assert "Weight 2026-01-05 (kg)" in text_cells
        assert "Weight 2026-01-20 (kg)" in text_cells
        assert "Average GMD (kg/day)" in text_cells
        assert "Total Gain (kg)" in text_cells
        assert "C001" in text_cells

    def test_row_count_bound_applies(self, clock: FixedClock) -> None:
        labels = {index: f"C{index:03d}" for index in range(1, MAX_MATRIX_ROWS + 2)}
        result = build_weight_matrix(
            cattle_labels=labels,
            dates=[date(2026, 1, 5)],
            weights={},
        )
        assert len(result.rows) == MAX_MATRIX_ROWS
