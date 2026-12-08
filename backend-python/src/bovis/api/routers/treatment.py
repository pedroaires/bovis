"""Medication catalog and structured treatment routes."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, NoReturn

from fastapi import APIRouter, Depends, status

from bovis.application.context import CommandContext
from bovis.application.queries import PagedQueries
from bovis.application.treatment import (
    CreateMedication,
    CreateTreatment,
    DeleteTreatment,
    GetMedication,
    GetTreatmentHistory,
    UpdateMedication,
    UpdateTreatment,
)
from bovis.domain.errors import DomainError

from ..conventions import Page, PageParams
from ..dependencies import (
    get_command_context,
    get_create_medication_handler,
    get_create_treatment_handler,
    get_delete_treatment_handler,
    get_get_medication_handler,
    get_paged_queries,
    get_treatment_history_handler,
    get_update_medication_handler,
    get_update_treatment_handler,
)
from ..presenters import present
from ..schemas.treatment import (
    MedicationCreateRequest,
    MedicationResponse,
    MedicationUpdateRequest,
    TreatmentCreateRequest,
    TreatmentDeleteRequest,
    TreatmentHistoryResponse,
    TreatmentResponse,
    TreatmentUpdateRequest,
)

medications_router = APIRouter(
    prefix="/api/v1/medications",
    tags=["medications"],
    dependencies=[Depends(get_command_context)],
)
treatments_router = APIRouter(
    prefix="/api/v1/treatments",
    tags=["treatments"],
    dependencies=[Depends(get_command_context)],
)


def _handle_domain_error(exc: DomainError) -> NoReturn:
    """Preserve the stable error code for the application's problem-detail handler."""
    raise exc


@medications_router.post(
    "",
    response_model=MedicationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_medication(
    request: MedicationCreateRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[CreateMedication, Depends(get_create_medication_handler, scope="function")],
) -> dict[str, object]:
    """Create an explicit medication catalog entry."""
    try:
        medication = await handler(
            context,
            name=request.name,
            display_name=request.display_name,
            notes=request.notes,
        )
        return present(medication)
    except DomainError as exc:
        _handle_domain_error(exc)


@medications_router.get("", response_model=Page[MedicationResponse])
async def list_medications(
    pagination: PageParams,
    queries: Annotated[PagedQueries, Depends(get_paged_queries)],
) -> dict[str, Any]:
    """Page medications by permanent ID ascending."""
    return await queries.list("medications", pagination)


@medications_router.get("/{medication_id}", response_model=MedicationResponse)
async def get_medication(
    medication_id: int,
    handler: Annotated[GetMedication, Depends(get_get_medication_handler, scope="function")],
) -> dict[str, object]:
    """Return one medication by permanent identifier."""
    try:
        return await handler(medication_id)
    except DomainError as exc:
        _handle_domain_error(exc)


@medications_router.patch("/{medication_id}", response_model=MedicationResponse)
async def update_medication(
    medication_id: int,
    request: MedicationUpdateRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[UpdateMedication, Depends(get_update_medication_handler, scope="function")],
) -> dict[str, object]:
    """Update mutable medication catalog metadata."""
    try:
        medication = await handler(
            context,
            medication_id=medication_id,
            version=request.version,
            display_name=request.display_name,
            notes=request.notes,
            active=request.active,
        )
        return present(medication)
    except DomainError as exc:
        _handle_domain_error(exc)


@treatments_router.post(
    "",
    response_model=TreatmentResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"description": "Future administration date or missing items"},
        409: {"description": "Administration date outside an on-farm period"},
        404: {"description": "Cattle or referenced medication not found"},
    },
)
async def create_treatment(
    request: TreatmentCreateRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[CreateTreatment, Depends(get_create_treatment_handler, scope="function")],
) -> dict[str, object]:
    """Record one structured treatment with medication items atomically."""
    try:
        treatment = await handler(
            context,
            cattle_id=request.cattle_id,
            administration_date=request.administration_date,
            description=request.description,
            veterinarian=request.veterinarian,
            withdrawal_date=request.withdrawal_date,
            items=[
                {
                    "medication_id": item.medication_id,
                    "dosage": Decimal(str(item.dosage)),
                    "unit": item.unit,
                    "route": item.route,
                    "notes": item.notes,
                }
                for item in request.items
            ],
        )
        return present(treatment)
    except DomainError as exc:
        _handle_domain_error(exc)


@treatments_router.patch(
    "/{treatment_id}",
    response_model=TreatmentResponse,
    responses={
        400: {"description": "Invalid date, description, dosage, unit, or empty replacement items"},
        404: {"description": "Treatment or referenced medication not found"},
        409: {"description": "Stale version or administration date outside an on-farm period"},
    },
)
async def update_treatment(
    treatment_id: int,
    request: TreatmentUpdateRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[UpdateTreatment, Depends(get_update_treatment_handler, scope="function")],
) -> dict[str, object]:
    """Correct one treatment using an optimistic version."""
    try:
        treatment = await handler(
            context,
            treatment_id=treatment_id,
            version=request.version,
            administration_date=request.administration_date,
            description=request.description,
            veterinarian=request.veterinarian,
            withdrawal_date=request.withdrawal_date,
            items=(
                [
                    {
                        "medication_id": item.medication_id,
                        "dosage": Decimal(str(item.dosage)),
                        "unit": item.unit,
                        "route": item.route,
                        "notes": item.notes,
                    }
                    for item in request.items
                ]
                if request.items is not None
                else None
            ),
        )
        return present(treatment)
    except DomainError as exc:
        _handle_domain_error(exc)


@treatments_router.delete(
    "/{treatment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        400: {"description": "Deletion reason is blank"},
        404: {"description": "Treatment not found"},
    },
)
async def delete_treatment(
    treatment_id: int,
    request: TreatmentDeleteRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[DeleteTreatment, Depends(get_delete_treatment_handler, scope="function")],
) -> None:
    """Physically delete one treatment and its items with audit evidence."""
    try:
        await handler(context, treatment_id=treatment_id, reason=request.reason)
    except DomainError as exc:
        _handle_domain_error(exc)


@treatments_router.get(
    "/cattle/{cattle_id}/history",
    response_model=TreatmentHistoryResponse,
)
async def get_treatment_history(
    cattle_id: int,
    pagination: PageParams,
    handler: Annotated[
        GetTreatmentHistory, Depends(get_treatment_history_handler, scope="function")
    ],
) -> dict[str, object]:
    """Return a configured bounded page ordered by administration date DESC, ID DESC."""
    try:
        return await handler(cattle_id, page=pagination.page, size=pagination.size)
    except DomainError as exc:
        _handle_domain_error(exc)


__all__ = ["medications_router", "treatments_router"]
