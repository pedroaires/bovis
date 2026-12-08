"""Authentication and token lifecycle routes."""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse

from bovis.application.identity import (
    AuthenticateUser,
    Logout,
    RefreshAccessToken,
    RefreshRejection,
)
from bovis.domain.errors import DomainError
from bovis.domain.identity import User as UserEntity

from ..dependencies import (
    get_current_user,
    get_login_handler,
    get_logout_handler,
    get_refresh_handler,
)
from ..presenters import present
from ..problem_details import ProblemDetail
from ..schemas.identity import (
    LoginRequest,
    LoginResponse,
    LogoutRequest,
    RefreshRequest,
    TokenResponse,
    UserResponse,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _handle_domain_error(exc: DomainError) -> NoReturn:
    """Preserve stable domain codes for the common handler."""
    raise exc


@router.post("/login", response_model=LoginResponse, status_code=status.HTTP_200_OK)
async def login(
    request: LoginRequest,
    handler: Annotated[AuthenticateUser, Depends(get_login_handler)],
) -> dict[str, object]:
    """Authenticate an active user and issue access/refresh tokens."""
    try:
        return await handler(email=request.email, password=request.password)
    except DomainError as exc:
        _handle_domain_error(exc)


@router.post("/refresh", response_model=TokenResponse, status_code=status.HTTP_200_OK)
async def refresh(
    request: RefreshRequest,
    http_request: Request,
    handler: Annotated[RefreshAccessToken, Depends(get_refresh_handler)],
) -> dict[str, object] | JSONResponse:
    """Rotate a refresh token and return a new access token."""
    try:
        outcome = await handler.execute(refresh_token=request.refresh_token)
        if isinstance(outcome, RefreshRejection):
            return JSONResponse(
                status_code=401,
                media_type="application/problem+json",
                content=ProblemDetail(
                    title="Unauthorized",
                    status=401,
                    code=outcome.code,
                    detail=outcome.detail,
                    request_id=http_request.state.request_id,
                    instance=http_request.url.path,
                ).as_dict(),
            )
        return outcome
    except DomainError as exc:
        _handle_domain_error(exc)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: LogoutRequest,
    handler: Annotated[Logout, Depends(get_logout_handler)],
) -> None:
    """Revoke the presented refresh session."""
    try:
        await handler(refresh_token=request.refresh_token)
    except DomainError as exc:
        _handle_domain_error(exc)


@router.get("/me", response_model=UserResponse)
async def me(
    current_user: Annotated[UserEntity, Depends(get_current_user)],
) -> dict[str, object]:
    """Return the authenticated user's public account fields."""
    return present(current_user)


__all__ = ["router"]
