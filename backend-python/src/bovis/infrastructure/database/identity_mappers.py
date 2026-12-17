"""Explicit translations for identity records."""

from bovis.domain.identity import RefreshSession, User
from bovis.infrastructure.database import models


def user_to_domain(row: models.User) -> User:
    return User(
        id=row.id,
        email=row.email,
        normalized_email=row.normalized_email,
        display_name=row.display_name,
        password_hash=row.password_hash,
        is_admin=row.is_admin,
        active=row.active,
        created_at=row.created_at,
        updated_at=row.updated_at,
        version=row.version,
        restored=True,
    )


def user_to_orm(entity: User) -> models.User:
    return models.User(
        id=entity.id,
        email=entity.email,
        normalized_email=entity.normalized_email,
        display_name=entity.display_name,
        password_hash=entity.password_hash,
        is_admin=entity.is_admin,
        active=entity.active,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
        version=entity.version,
    )


def session_to_domain(row: models.RefreshSession) -> RefreshSession:
    return RefreshSession(
        id=row.id,
        user_id=row.user_id,
        token_hash=row.token_hash,
        family_id=row.family_id,
        revoked=row.revoked,
        rotated_at=row.rotated_at,
        expires_at=row.expires_at,
        created_at=row.created_at,
    )


def session_to_orm(entity: RefreshSession) -> models.RefreshSession:
    return models.RefreshSession(
        id=entity.id,
        user_id=entity.user_id,
        token_hash=entity.token_hash,
        family_id=entity.family_id,
        revoked=entity.revoked,
        rotated_at=entity.rotated_at,
        expires_at=entity.expires_at,
        created_at=entity.created_at,
    )
