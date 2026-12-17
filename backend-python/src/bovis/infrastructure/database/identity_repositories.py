"""Identity persistence with explicit domain mappings and staged updates."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.ports import RefreshSessionRepository, UserRepository
from bovis.domain.cattle import StaleVersionError
from bovis.domain.identity import RefreshSession, User
from bovis.infrastructure.database.identity_mappers import (
    session_to_domain,
    session_to_orm,
    user_to_domain,
    user_to_orm,
)
from bovis.infrastructure.database.models import RefreshSession as RefreshSessionORM
from bovis.infrastructure.database.models import User as UserORM


class SQLAlchemyUserRepository(UserRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._loaded: dict[int, tuple[User, UserORM, int]] = {}

    def _domain(self, row: UserORM) -> User:
        entity = user_to_domain(row)
        self._loaded[id(entity)] = (entity, row, row.version)
        return entity

    async def get(self, user_id: int) -> User | None:
        row = await self._session.get(UserORM, user_id)
        return self._domain(row) if row is not None else None

    async def get_by_normalized_email(self, normalized_email: str) -> User | None:
        result = await self._session.execute(
            select(UserORM).where(UserORM.normalized_email == normalized_email),
        )
        row = result.scalar_one_or_none()
        return self._domain(row) if row is not None else None

    async def add(self, user: User) -> None:
        row = user_to_orm(user)
        self._session.add(row)
        self._loaded[id(user)] = (user, row, user.version)

    async def save(self, user: User) -> None:
        loaded = self._loaded.get(id(user))
        row = loaded[1] if loaded else await self._session.get(UserORM, user.id)
        expected = loaded[2] if loaded else user.version - 1
        if row is None or row.version != expected or user.version < expected:
            raise StaleVersionError("stale version")
        row.display_name = user.display_name
        row.password_hash = user.password_hash
        row.is_admin = user.is_admin
        row.active = user.active
        row.updated_at = user.updated_at
        row.version = user.version
        self._loaded[id(user)] = (user, row, user.version)

    async def list(self) -> list[User]:
        result = await self._session.execute(select(UserORM).order_by(UserORM.id))
        return [self._domain(row) for row in result.scalars().all()]


class SQLAlchemyRefreshSessionRepository(RefreshSessionRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, session_id: int) -> RefreshSession | None:
        row = await self._session.get(RefreshSessionORM, session_id)
        return session_to_domain(row) if row is not None else None

    async def get_by_token_hash(self, token_hash: str) -> RefreshSession | None:
        result = await self._session.execute(
            select(RefreshSessionORM).where(RefreshSessionORM.token_hash == token_hash),
        )
        row = result.scalar_one_or_none()
        return session_to_domain(row) if row is not None else None

    async def add(self, session: RefreshSession) -> None:
        self._session.add(session_to_orm(session))

    async def save(self, session: RefreshSession) -> None:
        row = await self._session.get(RefreshSessionORM, session.id)
        if row is None:
            raise StaleVersionError("refresh session no longer exists")
        # Revocation is monotonic, including detached/stale session saves.
        row.revoked = row.revoked or session.revoked
        if session.rotated_at is not None:
            row.rotated_at = session.rotated_at

    async def list_by_family(self, family_id: str) -> list[RefreshSession]:
        result = await self._session.execute(
            select(RefreshSessionORM)
            .where(RefreshSessionORM.family_id == family_id)
            .order_by(RefreshSessionORM.id),
        )
        return [session_to_domain(row) for row in result.scalars().all()]


__all__ = ["SQLAlchemyUserRepository", "SQLAlchemyRefreshSessionRepository"]
