"""SQLAlchemy-backed identity repositories."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.ports import RefreshSession as RefreshSessionEntity
from bovis.application.ports import RefreshSessionRepository, UserRepository
from bovis.application.ports import User as UserEntity
from bovis.infrastructure.database.models import RefreshSession as RefreshSessionORM
from bovis.infrastructure.database.models import User as UserORM


class SQLAlchemyUserRepository(UserRepository):
    """SQLAlchemy implementation of the user repository port."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize with the shared async session."""
        self._session = session

    async def get(self, user_id: int) -> UserEntity | None:
        """Return the user with the given permanent identifier."""
        return await self._session.get(UserORM, user_id)

    async def get_by_normalized_email(self, normalized_email: str) -> UserEntity | None:
        """Return the user with the given normalized email, if any."""
        result = await self._session.execute(
            select(UserORM).where(UserORM.normalized_email == normalized_email),
        )
        return result.scalar_one_or_none()

    async def add(self, user: UserEntity) -> None:
        """Stage a user for insertion on the next flush/commit.

        When a domain ``User`` is supplied, it is converted to the ORM model
        before staging.
        """
        if isinstance(user, UserORM):
            self._session.add(user)
            return
        orm_user = UserORM(
            id=user.id,
            email=user.email,
            normalized_email=user.normalized_email,
            display_name=user.display_name,
            password_hash=user.password_hash,
            is_admin=user.is_admin,
            active=user.active,
            created_at=user.created_at,
            updated_at=user.updated_at,
            version=user.version,
        )
        self._session.add(orm_user)

    async def list(self) -> list[UserEntity]:
        """Return all users ordered by ID."""
        result = await self._session.execute(select(UserORM).order_by(UserORM.id))
        return list(result.scalars().all())


class SQLAlchemyRefreshSessionRepository(RefreshSessionRepository):
    """SQLAlchemy implementation of the refresh-session repository port."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize with the shared async session."""
        self._session = session

    async def get(self, session_id: int) -> RefreshSessionEntity | None:
        """Return the session with the given permanent identifier."""
        return await self._session.get(RefreshSessionORM, session_id)

    async def get_by_token_hash(self, token_hash: str) -> RefreshSessionEntity | None:
        """Return the session with the given token hash, if any."""
        result = await self._session.execute(
            select(RefreshSessionORM).where(RefreshSessionORM.token_hash == token_hash),
        )
        return result.scalar_one_or_none()

    async def add(self, session: RefreshSessionEntity) -> None:
        """Stage a session for insertion on the next flush/commit.

        When a domain ``RefreshSession`` is supplied, it is converted to the ORM
        model before staging.
        """
        if isinstance(session, RefreshSessionORM):
            self._session.add(session)
            return
        orm_session = RefreshSessionORM(
            id=session.id,
            user_id=session.user_id,
            token_hash=session.token_hash,
            family_id=session.family_id,
            revoked=session.revoked,
            rotated_at=session.rotated_at,
            expires_at=session.expires_at,
            created_at=session.created_at,
        )
        self._session.add(orm_session)

    async def list_by_family(self, family_id: str) -> list[RefreshSessionEntity]:
        """Return all sessions in the given family ordered by ID."""
        result = await self._session.execute(
            select(RefreshSessionORM)
            .where(RefreshSessionORM.family_id == family_id)
            .order_by(RefreshSessionORM.id),
        )
        return list(result.scalars().all())


__all__ = ["SQLAlchemyUserRepository", "SQLAlchemyRefreshSessionRepository"]
