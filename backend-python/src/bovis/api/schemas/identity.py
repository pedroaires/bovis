"""Pydantic request/response schemas for identity routes.

All field names, enum values, and error messages use English.
"""

from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field


class LoginRequest(BaseModel):
    """Email and password login request."""

    email: EmailStr
    password: str = Field(..., min_length=8)


class TokenPair(BaseModel):
    """Access and refresh token pair."""

    access_token: str
    refresh_token: str


class UserPublic(BaseModel):
    """Public user account fields."""

    id: int
    email: str
    display_name: str
    is_admin: bool
    active: bool
    version: int


class LoginResponse(TokenPair):
    """Successful login response."""

    user: UserPublic


class TokenResponse(TokenPair):
    """Successful refresh response."""

    user: UserPublic


class RefreshRequest(BaseModel):
    """Refresh-token rotation request."""

    refresh_token: str


class LogoutRequest(BaseModel):
    """Logout request that revokes a refresh session."""

    refresh_token: str


class CreateUserRequest(BaseModel):
    """Administrator user-creation request."""

    email: EmailStr
    display_name: str = Field(..., min_length=1)
    password: str = Field(..., min_length=8)
    is_admin: bool = False


class UpdateUserRequest(BaseModel):
    """Administrator user-update request."""

    version: int = Field(gt=0)
    display_name: str | None = Field(None, min_length=1)
    is_admin: bool | None = None
    active: bool | None = None


class UserResponse(UserPublic):
    """User detail/list response."""


__all__ = [
    "LoginRequest",
    "LoginResponse",
    "TokenResponse",
    "RefreshRequest",
    "LogoutRequest",
    "CreateUserRequest",
    "UpdateUserRequest",
    "UserResponse",
    "UserPublic",
    "TokenPair",
]
