"""Independent weighing measurement and performance report routes."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, NoReturn

from fastapi import APIRouter, Depends, Query, Response, status

from bovis.application.context import CommandContext
from bovis.application.queries import PagedQueries
from bovis.application.weighing import (
    ChangeWeighingGroupDate,
    CreateWeighing,
    DeleteWeighing,
    DeleteWeighingGroup,
    ExportWeightComparison,
    GetCattlePerformance,
    GetGroupedSummaries,
    GetHerdSummary,
    GetLatestWeight,
    GetWeightMatrix,
    IdempotentWeighingBatch,
    UpdateWeighing,
)
from bovis.domain.errors import DomainError
from bovis.domain.weighing import WeightMatrixResult

from ..conventions import IdempotencyKey, Page, PageParams
from ..dependencies import (
    get_cattle_performance_handler,
    get_change_weighing_group_date_handler,
    get_command_context,
    get_create_weighing_batch_handler,
    get_create_weighing_handler,
    get_delete_weighing_group_handler,
    get_delete_weighing_handler,
    get_export_weight_comparison_handler,
    get_grouped_summaries_handler,
    get_herd_summary_handler,
    get_latest_weight_handler,
    get_paged_queries,
    get_update_weighing_handler,
    get_weight_matrix_handler,
)
from ..presenters import present
from ..schemas.weighing import (
    GroupedSummaryResponse,
    HerdSummaryResponse,
    MatrixDatesRequest,
    MatrixResponse,
    MatrixRowResponse,
    PerformanceResponse,
    WeighingBatchCreateRequest,
    WeighingCreateRequest,
    WeighingDeleteRequest,
    WeighingGroupDateChangeRequest,
    WeighingRecordDeleteRequest,
    WeighingResponse,
    WeighingUpdateRequest,
)

router = APIRouter(
    prefix="/api/v1/weighings", tags=["weighings"], dependencies=[Depends(get_command_context)]
)

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _handle_domain_error(exc: DomainError) -> NoReturn:
    """Preserve stable domain codes for the common handler."""
    raise exc


@router.post(
    "",
    response_model=WeighingResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_weighing(
    request: WeighingCreateRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[CreateWeighing, Depends(get_create_weighing_handler)],
) -> dict[str, object]:
    """Record one independent weight measurement for one cattle."""
    try:
        weighing = await handler(
            context,
            cattle_id=request.cattle_id,
            weight=Decimal(str(request.weight)),
            recorded_date=request.recorded_date,
            description=request.description,
        )
        return present(weighing)
    except DomainError as exc:
        _handle_domain_error(exc)


@router.post(
    "/batch",
    response_model=list[WeighingResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_weighing_batch(
    request: WeighingBatchCreateRequest,
    idempotency_key: IdempotencyKey,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[IdempotentWeighingBatch, Depends(get_create_weighing_batch_handler)],
) -> list[dict[str, object]]:
    """Record an atomic batch of measurements; any failure persists nothing."""
    try:
        batch = await handler(
            context,
            idempotency_key=idempotency_key,
            items=[
                {
                    "cattle_id": item.cattle_id,
                    "weight": Decimal(str(item.weight)),
                    "recorded_date": item.recorded_date,
                    "description": item.description,
                }
                for item in request.items
            ],
        )
        return batch
    except DomainError as exc:
        _handle_domain_error(exc)


@router.post("/groups/date-change", response_model=list[WeighingResponse])
async def change_weighing_group_date(
    request: WeighingGroupDateChangeRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    group_date: Annotated[date, Query()],
    handler: Annotated[ChangeWeighingGroupDate, Depends(get_change_weighing_group_date_handler)],
) -> list[dict[str, object]]:
    """Move every weighing recorded on one date to a new date atomically."""
    try:
        moved = await handler(context, group_date=group_date, new_date=request.new_date)
        return [present(weighing) for weighing in moved]
    except DomainError as exc:
        _handle_domain_error(exc)


@router.delete("/groups", status_code=status.HTTP_204_NO_CONTENT)
async def delete_weighing_group(
    context: Annotated[CommandContext, Depends(get_command_context)],
    group_date: Annotated[date, Query()],
    handler: Annotated[DeleteWeighingGroup, Depends(get_delete_weighing_group_handler)],
    request: WeighingDeleteRequest | None = None,
) -> None:
    """Delete every weighing recorded on one date with audit evidence."""
    try:
        reason = request.reason if request is not None else None
        await handler(context, group_date=group_date, reason=reason)
    except DomainError as exc:
        _handle_domain_error(exc)


@router.get("/groups", response_model=Page[GroupedSummaryResponse])
async def get_grouped_summaries(
    handler: Annotated[GetGroupedSummaries, Depends(get_grouped_summaries_handler)],
    pagination: PageParams,
) -> dict[str, Any]:
    """Page complete daily aggregates newest first; total counts dates."""
    return await handler(page=pagination.page, size=pagination.size)


@router.get("/herd-summary", response_model=HerdSummaryResponse)
async def get_herd_summary(
    handler: Annotated[GetHerdSummary, Depends(get_herd_summary_handler)],
    pagination: PageParams,
) -> dict[str, object]:
    """Return a bounded per-cattle performance page for the whole herd."""
    return await handler(page=pagination.page, size=pagination.size)


@router.get("/matrix", response_model=MatrixResponse)
async def get_weight_matrix(
    handler: Annotated[GetWeightMatrix, Depends(get_weight_matrix_handler)],
    dates: Annotated[list[date], Query()],
    cattle_ids: Annotated[list[int] | None, Query()] = None,
) -> dict[str, object]:
    """Return the deterministic weight comparison matrix for selected dates."""
    try:
        matrix = await handler(dates=dates, cattle_ids=cattle_ids)
        return _matrix_response(matrix)
    except DomainError as exc:
        _handle_domain_error(exc)


@router.post("/matrix/export")
async def export_weight_comparison(
    request: MatrixDatesRequest,
    handler: Annotated[ExportWeightComparison, Depends(get_export_weight_comparison_handler)],
) -> Response:
    """Export an XLSX weight comparison matching the matrix report."""
    try:
        content = await handler(dates=request.dates, cattle_ids=request.cattle_ids)
        return Response(
            content=content,
            media_type=XLSX_MEDIA_TYPE,
            headers={"Content-Disposition": 'attachment; filename="weight-comparison.xlsx"'},
        )
    except DomainError as exc:
        _handle_domain_error(exc)


@router.get("/cattle/{cattle_id}/latest", response_model=WeighingResponse | None)
async def get_latest_weight(
    cattle_id: int,
    handler: Annotated[GetLatestWeight, Depends(get_latest_weight_handler)],
) -> dict[str, object] | None:
    """Return the latest measurement for one cattle, if any."""
    try:
        return await handler(cattle_id)
    except DomainError as exc:
        _handle_domain_error(exc)


@router.get("/cattle/{cattle_id}/history", response_model=Page[WeighingResponse])
async def get_weighing_history(
    cattle_id: int,
    pagination: PageParams,
    queries: Annotated[PagedQueries, Depends(get_paged_queries)],
) -> dict[str, Any]:
    """Page measurement history by date then ID, descending."""
    return await queries.list("weighings", pagination, cattle_id=cattle_id)


@router.get("/cattle/{cattle_id}/performance", response_model=PerformanceResponse)
async def get_cattle_performance(
    cattle_id: int,
    handler: Annotated[GetCattlePerformance, Depends(get_cattle_performance_handler)],
) -> dict[str, object]:
    """Return latest weight, previous weight, and GMD for one cattle."""
    try:
        return await handler(cattle_id)
    except DomainError as exc:
        _handle_domain_error(exc)


@router.patch("/{weighing_id}", response_model=WeighingResponse)
async def update_weighing(
    weighing_id: int,
    request: WeighingUpdateRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[UpdateWeighing, Depends(get_update_weighing_handler)],
) -> dict[str, object]:
    """Correct one weighing using an optimistic version."""
    try:
        weighing = await handler(
            context,
            weighing_id=weighing_id,
            version=request.version,
            weight=Decimal(str(request.weight)) if request.weight is not None else None,
            description=request.description,
            recorded_date=request.recorded_date,
        )
        return present(weighing)
    except DomainError as exc:
        _handle_domain_error(exc)


@router.delete("/{weighing_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_weighing(
    weighing_id: int,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[DeleteWeighing, Depends(get_delete_weighing_handler)],
    request: WeighingRecordDeleteRequest,
) -> None:
    """Physically delete one weighing and record its prior state."""
    try:
        await handler(
            context, weighing_id=weighing_id, version=request.version, reason=request.reason
        )
    except DomainError as exc:
        _handle_domain_error(exc)


def _matrix_response(matrix: WeightMatrixResult) -> dict[str, object]:
    """Render the matrix result model as a response dictionary."""
    rows = [
        MatrixRowResponse(
            cattle_id=row.cattle_id,
            cattle_number=row.cattle_number,
            weights=[float(weight) if weight is not None else None for weight in row.weights],
            interval_gmds=[float(gmd) if gmd is not None else None for gmd in row.interval_gmds],
            average_gmd=float(row.average_gmd) if row.average_gmd is not None else None,
            total_gain=float(row.total_gain) if row.total_gain is not None else None,
        )
        for row in matrix.rows
    ]
    response = MatrixResponse(dates=list(matrix.dates), rows=rows)
    return response.model_dump(mode="json", by_alias=True)


__all__ = ["router"]
