from datetime import date
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.identity import AuthenticateUser, RefreshAccessToken
from bovis.domain.identity import User
from bovis.infrastructure.database.unit_of_work import SQLAlchemyUnitOfWork
from bovis.infrastructure.fakes import (
    DeterministicIdentifier,
    FakePasswordHasher,
    FakeTokenService,
    FixedClock,
)
from bovis.infrastructure.fakes.identity import (
    FakeLoginLimiter,
    InMemoryRefreshSessionRepository,
    InMemoryUserRepository,
)


async def login_and_refresh():
    users, sessions = InMemoryUserRepository(), InMemoryRefreshSessionRepository()
    clock, ids, tokens = (
        FixedClock(today=date(2026, 1, 1)),
        DeterministicIdentifier(),
        FakeTokenService(),
    )
    hasher = FakePasswordHasher()
    await users.add(
        User(
            id=100,
            email="user@example.com",
            normalized_email="user@example.com",
            display_name="User",
            password_hash=hasher.hash("password123"),
            is_admin=False,
            active=True,
            created_at=clock.now(),
            updated_at=clock.now(),
        )
    )
    users.commit()
    login = AuthenticateUser(users, sessions, hasher, tokens, ids, clock, FakeLoginLimiter())
    result = await login("user@example.com", "password123")
    sessions.commit()
    return result, sessions, RefreshAccessToken(users, sessions, tokens, ids, clock)


async def test_no_refresh_secret_is_persisted_in_family_metadata():
    result, sessions, _ = await login_and_refresh()
    token = result["refresh_token"]
    records = await sessions.list_by_family(token)
    assert records == [], "family ID must not be a refresh credential"
    for session in sessions.committed.values():
        assert session.family_id != token
        assert session.token_hash != token


async def test_reuse_outcome_commits_revocation_before_authentication_rejection():
    result, sessions, refresh = await login_and_refresh()
    rotated = await refresh.execute(result["refresh_token"])
    sessions.commit()
    session = AsyncMock(spec=AsyncSession)
    async with SQLAlchemyUnitOfWork(Mock(return_value=session)):
        outcome = await refresh.execute(result["refresh_token"])
    assert outcome.code == "REFRESH_REUSE"
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()
    # The replacement token belongs to the same now-revoked family.
    with pytest.raises(Exception) as error:
        await refresh(rotated["refresh_token"])
    assert error.value.code == "REFRESH_REUSE"


async def test_unexpected_security_failure_rolls_back():
    _, _, refresh = await login_and_refresh()
    refresh._refresh_sessions.get_by_token_hash = AsyncMock(side_effect=RuntimeError("storage"))
    session = AsyncMock(spec=AsyncSession)
    with pytest.raises(RuntimeError):
        async with SQLAlchemyUnitOfWork(Mock(return_value=session)):
            await refresh.execute("opaque-token")
    session.commit.assert_not_awaited()
    session.rollback.assert_awaited_once()
