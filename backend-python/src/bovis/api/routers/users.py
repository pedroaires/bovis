"""Administrator user-management routes."""

from __future__ import annotations

from typing import Annotated, Any, NoReturn

from fastapi import APIRouter, Depends, status

from bovis.application.context import CommandContext
from bovis.application.identity import CreateUser, UpdateUser
from bovis.application.queries import PagedQueries
from bovis.domain.errors import DomainError

from ..conventions import Page, PageParams
from ..dependencies import (
    get_admin_context,
    get_create_user_handler,
    get_paged_queries,
    get_update_user_handler,
)
from ..presenters import present
from ..schemas.identity import (
    CreateUserRequest,
    UpdateUserRequest,
    UserResponse,
)

router = APIRouter(prefix="/api/v1/users", tags=["users"])


def _handle_domain_error(exc: DomainError) -> NoReturn:
    """Preserve stable domain codes for the common handler."""
    raise exc


@router.get("", response_model=Page[UserResponse])
async def list_users(
    context: Annotated[CommandContext, Depends(get_admin_context)],
    pagination: PageParams,
    queries: Annotated[PagedQueries, Depends(get_paged_queries)],
) -> dict[str, Any]:
    """Page user accounts by permanent ID ascending (administrators only)."""
    return await queries.list("users", pagination)


@router.post(
    "",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_user(
    request: CreateUserRequest,
    context: Annotated[CommandContext, Depends(get_admin_context)],
    handler: Annotated[CreateUser, Depends(get_create_user_handler)],
) -> dict[str, object]:
    """Create a new user account (administrators only)."""
    try:
        user = await handler(
            context,
            email=request.email,
            display_name=request.display_name,
            password=request.password,
            is_admin=request.is_admin,
        )
        return present(user)
    except DomainError as exc:
        _handle_domain_error(exc)


@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: int,
    request: UpdateUserRequest,
    context: Annotated[CommandContext, Depends(get_admin_context)],
    handler: Annotated[UpdateUser, Depends(get_update_user_handler)],
) -> dict[str, object]:
    """Update a user account (administrators only)."""
    try:
        user = await handler(
            context,
            user_id=user_id,
            version=request.version,
            display_name=request.display_name,
            is_admin=request.is_admin,
            active=request.active,
        )
        return present(user)
    except DomainError as exc:
        _handle_domain_error(exc)


__all__ = ["router"]
