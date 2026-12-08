"""Breed catalog and cattle registry routes."""

from __future__ import annotations

from typing import Annotated, Any, NoReturn

from fastapi import APIRouter, Depends, Query, status

from bovis.application.cattle import (
    ArchiveCattle,
    CreateBreed,
    DeleteBreed,
    GetBreed,
    GetCattle,
    MarkCattleDead,
    RegisterCattleDirectly,
    UpdateCattleMetadata,
)
from bovis.application.context import CommandContext
from bovis.application.queries import PagedQueries
from bovis.domain.cattle import CattleOrigin, CattleStatus
from bovis.domain.errors import DomainError

from ..conventions import Page, PageParams
from ..dependencies import (
    get_archive_cattle_handler,
    get_command_context,
    get_create_breed_handler,
    get_delete_breed_handler,
    get_get_breed_handler,
    get_get_cattle_handler,
    get_mark_cattle_dead_handler,
    get_paged_queries,
    get_register_cattle_handler,
    get_update_cattle_metadata_handler,
)
from ..presenters import present
from ..schemas.cattle import (
    BreedCreateRequest,
    BreedResponse,
    CattleDeathRequest,
    CattleMetadataUpdateRequest,
    CattleRegisterRequest,
    CattleResponse,
    CattleStatusEventResponse,
)

breeds_router = APIRouter(
    prefix="/api/v1/breeds", tags=["breeds"], dependencies=[Depends(get_command_context)]
)
cattle_router = APIRouter(
    prefix="/api/v1/cattle", tags=["cattle"], dependencies=[Depends(get_command_context)]
)


def _handle_domain_error(exc: DomainError) -> NoReturn:
    """Preserve domain codes for the canonical application exception handler."""
    raise exc


@breeds_router.post(
    "",
    response_model=BreedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_breed(
    request: BreedCreateRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[CreateBreed, Depends(get_create_breed_handler)],
) -> dict[str, object]:
    """Create an explicit breed catalog entry."""
    try:
        breed = await handler(context, name=request.name, display_name=request.display_name)
        return present(breed)
    except DomainError as exc:
        _handle_domain_error(exc)


@breeds_router.get("", response_model=Page[BreedResponse])
async def list_breeds(
    pagination: PageParams,
    queries: Annotated[PagedQueries, Depends(get_paged_queries)],
) -> dict[str, Any]:
    """Page breeds by permanent ID ascending."""
    return await queries.list("breeds", pagination)


@breeds_router.get("/{breed_id}", response_model=BreedResponse)
async def get_breed(
    breed_id: int,
    handler: Annotated[GetBreed, Depends(get_get_breed_handler)],
) -> dict[str, object]:
    """Return one breed by permanent identifier."""
    try:
        return await handler(breed_id)
    except DomainError as exc:
        _handle_domain_error(exc)


@breeds_router.delete("/{breed_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_breed(
    breed_id: int,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[DeleteBreed, Depends(get_delete_breed_handler)],
) -> None:
    """Delete a breed that is not referenced by any cattle."""
    try:
        await handler(context, breed_id=breed_id)
    except DomainError as exc:
        _handle_domain_error(exc)


@cattle_router.post(
    "",
    response_model=CattleResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_cattle(
    request: CattleRegisterRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[RegisterCattleDirectly, Depends(get_register_cattle_handler)],
) -> dict[str, object]:
    """Register cattle directly as on-farm with an initial status event."""
    try:
        cattle = await handler(
            context,
            cattle_number=request.cattle_number,
            breed_id=request.breed_id,
            registration_date=request.registration_date,
            notes=request.notes,
            birth_date=request.birth_date,
            confirm_duplicate_numbers=request.confirm_duplicate_numbers,
        )
        return present(cattle)
    except DomainError as exc:
        _handle_domain_error(exc)


@cattle_router.get("", response_model=Page[CattleResponse])
async def search_cattle(
    pagination: PageParams,
    queries: Annotated[PagedQueries, Depends(get_paged_queries)],
    cattle_number: Annotated[str | None, Query(alias="cattleNumber")] = None,
    breed_id: Annotated[int | None, Query(alias="breedId")] = None,
    cattle_status: Annotated[CattleStatus | None, Query(alias="status")] = None,
    origin: Annotated[CattleOrigin | None, Query()] = None,
    archived: Annotated[bool | None, Query()] = None,
) -> dict[str, Any]:
    """Page matching cattle by permanent ID ascending; enum filters are validated."""
    return await queries.list(
        "cattle",
        pagination,
        cattle_number=cattle_number,
        breed_id=breed_id,
        status=cattle_status,
        origin=origin,
        archived=archived,
    )


@cattle_router.get("/{cattle_id}", response_model=CattleResponse)
async def get_cattle(
    cattle_id: int,
    handler: Annotated[GetCattle, Depends(get_get_cattle_handler)],
) -> dict[str, object]:
    """Return one retained cattle record by permanent identifier."""
    try:
        return await handler(cattle_id)
    except DomainError as exc:
        _handle_domain_error(exc)


@cattle_router.patch("/{cattle_id}/metadata", response_model=CattleResponse)
async def update_cattle_metadata(
    cattle_id: int,
    request: CattleMetadataUpdateRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[UpdateCattleMetadata, Depends(get_update_cattle_metadata_handler)],
) -> dict[str, object]:
    """Correct mutable cattle metadata using an optimistic version."""
    try:
        cattle = await handler(
            context,
            cattle_id=cattle_id,
            version=request.version,
            notes=request.notes,
            birth_date=request.birth_date,
        )
        return present(cattle)
    except DomainError as exc:
        _handle_domain_error(exc)


@cattle_router.post("/{cattle_id}/death", response_model=CattleResponse)
async def mark_cattle_dead(
    cattle_id: int,
    request: CattleDeathRequest,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[MarkCattleDead, Depends(get_mark_cattle_dead_handler)],
) -> dict[str, object]:
    """Mark on-farm cattle as dead on a non-future effective date."""
    try:
        cattle = await handler(
            context,
            cattle_id=cattle_id,
            effective_date=request.effective_date,
            reason=request.reason,
        )
        return present(cattle)
    except DomainError as exc:
        _handle_domain_error(exc)


@cattle_router.post("/{cattle_id}/archive", response_model=CattleResponse)
async def archive_cattle(
    cattle_id: int,
    context: Annotated[CommandContext, Depends(get_command_context)],
    handler: Annotated[ArchiveCattle, Depends(get_archive_cattle_handler)],
) -> dict[str, object]:
    """Archive retained cattle without changing its lifecycle status."""
    try:
        cattle = await handler(context, cattle_id=cattle_id)
        return present(cattle)
    except DomainError as exc:
        _handle_domain_error(exc)


@cattle_router.get("/{cattle_id}/history", response_model=Page[CattleStatusEventResponse])
async def get_cattle_history(
    cattle_id: int,
    pagination: PageParams,
    queries: Annotated[PagedQueries, Depends(get_paged_queries)],
) -> dict[str, Any]:
    """Page lifecycle events by effective date, creation time, then ID ascending."""
    return await queries.list("status_history", pagination, cattle_id=cattle_id)


__all__ = ["breeds_router", "cattle_router"]
