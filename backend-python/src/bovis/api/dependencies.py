"""FastAPI dependencies for identity and infrastructure wiring.

Dependencies create application ports and use cases without exposing SQLAlchemy
sessions directly to routers. The unit of work owns the session lifetime.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncEngine

from bovis.application.cattle import (
    ArchiveCattle,
    CreateBreed,
    DeleteBreed,
    GetBreed,
    GetCattle,
    GetCattleHistory,
    ListBreeds,
    MarkCattleDead,
    RegisterCattleDirectly,
    SearchCattle,
    UpdateCattleMetadata,
)
from bovis.application.context import CommandContext
from bovis.application.identity import (
    AuthenticateUser,
    CreateUser,
    GetCurrentUser,
    ListUsers,
    Logout,
    RefreshAccessToken,
    UpdateUser,
)
from bovis.application.ports import Clock, TokenService
from bovis.application.ports import User as UserEntity
from bovis.application.queries import PagedQueries
from bovis.application.transaction import TransactionCommands, TransactionQueries
from bovis.application.treatment import (
    CreateMedication,
    CreateTreatment,
    DeleteTreatment,
    GetMedication,
    GetTreatmentHistory,
    ListMedications,
    UpdateMedication,
    UpdateTreatment,
)
from bovis.application.weighing import (
    ChangeWeighingGroupDate,
    CreateWeighing,
    CreateWeighingBatch,
    DeleteWeighing,
    DeleteWeighingGroup,
    ExportWeightComparison,
    GetCattlePerformance,
    GetGroupedSummaries,
    GetHerdSummary,
    GetLatestWeight,
    GetWeighingHistory,
    GetWeightMatrix,
    IdempotentWeighingBatch,
    UpdateWeighing,
)
from bovis.config import Settings
from bovis.domain.errors import DomainError
from bovis.domain.identity import AuthenticationError, AuthorizationError
from bovis.infrastructure.adapters.audit import SQLAlchemyAuditStore
from bovis.infrastructure.adapters.clock import SystemClock
from bovis.infrastructure.adapters.identifier import RandomIdentifier
from bovis.infrastructure.adapters.login_limiter import InMemoryLoginLimiter
from bovis.infrastructure.adapters.security import JWTTokenService, PwdlibPasswordHasher
from bovis.infrastructure.adapters.transaction_idempotency import (
    SQLAlchemyTransactionIdempotencyStore,
)
from bovis.infrastructure.database.cattle_repositories import (
    SQLAlchemyBreedRepository,
    SQLAlchemyCattleRepository,
    SQLAlchemyCattleStatusEventRepository,
)
from bovis.infrastructure.database.identity_repositories import (
    SQLAlchemyRefreshSessionRepository,
    SQLAlchemyUserRepository,
)
from bovis.infrastructure.database.page_queries import SQLAlchemyPageReader
from bovis.infrastructure.database.transaction_repositories import SQLAlchemyTransactionRepository
from bovis.infrastructure.database.treatment_repositories import (
    SQLAlchemyMedicationRepository,
    SQLAlchemyTreatmentRepository,
)
from bovis.infrastructure.database.unit_of_work import SQLAlchemyUnitOfWork
from bovis.infrastructure.database.weighing_repositories import (
    SQLAlchemyWeighingRepository,
)
from bovis.infrastructure.reporting.weight_comparison import (
    build_weight_comparison_workbook,
)

security_scheme = HTTPBearer(auto_error=False)


async def get_settings(request: Request) -> Settings:
    """Return validated settings."""
    settings: Settings = request.app.state.settings
    return settings


def get_engine(request: Request) -> AsyncEngine:
    """Return the configured async engine.

    The engine is created on demand so application inspection does not require
    a running PostgreSQL instance.
    """
    engine: AsyncEngine = request.app.state.engine
    return engine


def get_clock() -> Clock:
    """Return the production clock."""
    return SystemClock()


def get_password_hasher() -> PwdlibPasswordHasher:
    """Return the production password hasher."""
    return PwdlibPasswordHasher()


def get_token_service(
    settings: Annotated[Settings, Depends(get_settings)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> JWTTokenService:
    """Return the production JWT token service."""
    return JWTTokenService(
        secret=settings.secret_key,
        access_token_expire_minutes=settings.access_token_expire_minutes,
        clock=clock,
    )


def get_login_limiter(request: Request) -> InMemoryLoginLimiter:
    """Return the process-local login limiter."""
    limiter: InMemoryLoginLimiter = request.app.state.login_limiter
    return limiter


async def get_uow(
    engine: Annotated[AsyncEngine, Depends(get_engine)],
) -> AsyncGenerator[SQLAlchemyUnitOfWork, None]:
    """Yield a unit of work tied to one async SQLAlchemy session."""
    session_factory = SQLAlchemyUnitOfWork.create_session_factory(engine)
    uow = SQLAlchemyUnitOfWork(session_factory)
    async with uow:
        yield uow


def _require_access_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security_scheme)],
    token_service: Annotated[TokenService, Depends(get_token_service)],
) -> dict[str, object]:
    """Decode the access token and return its payload."""
    if credentials is None:
        raise AuthenticationError("access token required")
    payload = token_service.decode_access_token(credentials.credentials)
    if payload is None:
        raise AuthenticationError("invalid access token")
    return payload


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security_scheme)],
    token_service: Annotated[TokenService, Depends(get_token_service)],
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> UserEntity:
    """Return the authenticated user entity."""
    payload = _require_access_token(credentials, token_service)
    user_id = int(str(payload.get("sub")))
    users = SQLAlchemyUserRepository(uow.session)
    user = await users.get(user_id)
    if user is None or not user.active:
        raise AuthenticationError("active user required")
    return user


async def get_admin_context(
    request: Request,
    current_user: Annotated[UserEntity, Depends(get_current_user)],
) -> CommandContext:
    """Return a command context for an administrator actor."""
    if not current_user.is_admin:
        raise AuthorizationError("administrator access required")
    return CommandContext(
        actor_id=current_user.id,
        request_id=request.state.request_id,
    )


async def get_command_context(
    request: Request,
    current_user: Annotated[UserEntity, Depends(get_current_user)],
) -> CommandContext:
    """Return a command context for the authenticated actor."""
    return CommandContext(
        actor_id=current_user.id,
        request_id=request.state.request_id,
    )


async def get_login_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    hasher: Annotated[PwdlibPasswordHasher, Depends(get_password_hasher)],
    token_service: Annotated[TokenService, Depends(get_token_service)],
    clock: Annotated[Clock, Depends(get_clock)],
    limiter: Annotated[InMemoryLoginLimiter, Depends(get_login_limiter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthenticateUser:
    """Return a configured login use case."""
    users = SQLAlchemyUserRepository(uow.session)
    sessions = SQLAlchemyRefreshSessionRepository(uow.session)
    return AuthenticateUser(
        users,
        sessions,
        hasher,
        token_service,
        RandomIdentifier(),
        clock,
        limiter,
        refresh_token_expire_days=settings.refresh_token_expire_days,
    )


async def get_refresh_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    token_service: Annotated[TokenService, Depends(get_token_service)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RefreshAccessToken:
    """Return a configured refresh use case."""
    users = SQLAlchemyUserRepository(uow.session)
    sessions = SQLAlchemyRefreshSessionRepository(uow.session)
    return RefreshAccessToken(
        users,
        sessions,
        token_service,
        RandomIdentifier(),
        clock,
        refresh_token_expire_days=settings.refresh_token_expire_days,
    )


async def get_logout_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    token_service: Annotated[TokenService, Depends(get_token_service)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> Logout:
    """Return a configured logout use case."""
    sessions = SQLAlchemyRefreshSessionRepository(uow.session)
    return Logout(sessions, token_service, clock)


async def get_create_user_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    hasher: Annotated[PwdlibPasswordHasher, Depends(get_password_hasher)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> CreateUser:
    """Return a configured user-creation use case."""
    users = SQLAlchemyUserRepository(uow.session)
    return CreateUser(users, hasher, RandomIdentifier(), clock)


async def get_list_users_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> ListUsers:
    """Return a configured user-list use case."""
    users = SQLAlchemyUserRepository(uow.session)
    return ListUsers(users)


async def get_update_user_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> UpdateUser:
    """Return a configured user-update use case."""
    users = SQLAlchemyUserRepository(uow.session)
    return UpdateUser(users)


async def get_current_user_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> GetCurrentUser:
    """Return a configured current-user use case."""
    users = SQLAlchemyUserRepository(uow.session)
    return GetCurrentUser(users)


def get_audit_store(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> SQLAlchemyAuditStore:
    """Return the audit store bound to the unit-of-work session."""
    return SQLAlchemyAuditStore(uow.session)


async def get_create_breed_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
) -> CreateBreed:
    """Return a configured breed-creation use case."""
    breeds = SQLAlchemyBreedRepository(uow.session)
    return CreateBreed(breeds, RandomIdentifier(), clock, audit)


async def get_list_breeds_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> ListBreeds:
    """Return a configured breed-list use case."""
    return ListBreeds(SQLAlchemyBreedRepository(uow.session))


async def get_get_breed_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> GetBreed:
    """Return a configured breed-detail use case."""
    return GetBreed(SQLAlchemyBreedRepository(uow.session))


async def get_delete_breed_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
) -> DeleteBreed:
    """Return a configured breed-deletion use case."""
    return DeleteBreed(
        SQLAlchemyBreedRepository(uow.session),
        SQLAlchemyCattleRepository(uow.session),
        clock,
        audit,
    )


async def get_register_cattle_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
) -> RegisterCattleDirectly:
    """Return a configured direct-registration use case."""
    return RegisterCattleDirectly(
        SQLAlchemyBreedRepository(uow.session),
        SQLAlchemyCattleRepository(uow.session),
        SQLAlchemyCattleStatusEventRepository(uow.session),
        RandomIdentifier(),
        clock,
        audit,
    )


async def get_get_cattle_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> GetCattle:
    """Return a configured cattle-detail use case."""
    return GetCattle(SQLAlchemyCattleRepository(uow.session))


async def get_search_cattle_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> SearchCattle:
    """Return a configured cattle-search use case."""
    return SearchCattle(SQLAlchemyCattleRepository(uow.session))


async def get_update_cattle_metadata_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
) -> UpdateCattleMetadata:
    """Return a configured metadata-correction use case."""
    return UpdateCattleMetadata(SQLAlchemyCattleRepository(uow.session), clock, audit)


async def get_mark_cattle_dead_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
) -> MarkCattleDead:
    """Return a configured death-registration use case."""
    return MarkCattleDead(
        SQLAlchemyCattleRepository(uow.session),
        SQLAlchemyCattleStatusEventRepository(uow.session),
        RandomIdentifier(),
        clock,
        audit,
    )


async def get_archive_cattle_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
) -> ArchiveCattle:
    """Return a configured archival use case."""
    return ArchiveCattle(SQLAlchemyCattleRepository(uow.session), clock, audit)


async def get_cattle_history_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> GetCattleHistory:
    """Return a configured status-history use case."""
    return GetCattleHistory(
        SQLAlchemyCattleRepository(uow.session),
        SQLAlchemyCattleStatusEventRepository(uow.session),
    )


async def get_create_weighing_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
) -> CreateWeighing:
    """Return a configured weighing-creation use case."""
    weighings = SQLAlchemyWeighingRepository(uow.session)
    return CreateWeighing(
        weighings,
        SQLAlchemyCattleRepository(uow.session),
        SQLAlchemyCattleStatusEventRepository(uow.session),
        RandomIdentifier(),
        clock,
        audit,
    )


async def get_create_weighing_batch_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> IdempotentWeighingBatch:
    """Return a configured weighing-batch use case."""
    weighings = SQLAlchemyWeighingRepository(uow.session)
    handler = CreateWeighingBatch(
        weighings,
        SQLAlchemyCattleRepository(uow.session),
        SQLAlchemyCattleStatusEventRepository(uow.session),
        RandomIdentifier(),
        clock,
        audit,
    )
    return IdempotentWeighingBatch(
        handler,
        SQLAlchemyTransactionIdempotencyStore(
            uow.session, clock, ttl_seconds=settings.idempotency_ttl_seconds
        ),
    )


async def get_update_weighing_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
) -> UpdateWeighing:
    """Return a configured weighing-correction use case."""
    return UpdateWeighing(
        SQLAlchemyWeighingRepository(uow.session),
        SQLAlchemyCattleStatusEventRepository(uow.session),
        clock,
        audit,
    )


async def get_delete_weighing_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
) -> DeleteWeighing:
    """Return a configured weighing-deletion use case."""
    return DeleteWeighing(SQLAlchemyWeighingRepository(uow.session), clock, audit)


async def get_change_weighing_group_date_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
) -> ChangeWeighingGroupDate:
    """Return a configured group date-change use case."""
    return ChangeWeighingGroupDate(
        SQLAlchemyWeighingRepository(uow.session),
        SQLAlchemyCattleStatusEventRepository(uow.session),
        clock,
        audit,
    )


async def get_delete_weighing_group_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_audit_store)],
) -> DeleteWeighingGroup:
    """Return a configured group-deletion use case."""
    return DeleteWeighingGroup(SQLAlchemyWeighingRepository(uow.session), clock, audit)


async def get_latest_weight_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> GetLatestWeight:
    """Return a configured latest-weight use case."""
    return GetLatestWeight(
        SQLAlchemyWeighingRepository(uow.session),
        SQLAlchemyCattleRepository(uow.session),
    )


async def get_weighing_history_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> GetWeighingHistory:
    """Return a configured weighing-history use case."""
    return GetWeighingHistory(
        SQLAlchemyWeighingRepository(uow.session),
        SQLAlchemyCattleRepository(uow.session),
    )


async def get_cattle_performance_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> GetCattlePerformance:
    """Return a configured single-cattle performance use case."""
    return GetCattlePerformance(
        SQLAlchemyWeighingRepository(uow.session),
        SQLAlchemyCattleRepository(uow.session),
    )


async def get_grouped_summaries_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    settings: Annotated[Settings, Depends(get_settings)],
) -> GetGroupedSummaries:
    """Return a configured grouped-summary use case."""
    return GetGroupedSummaries(
        SQLAlchemyWeighingRepository(uow.session), max_size=settings.max_page_size
    )


async def get_herd_summary_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    settings: Annotated[Settings, Depends(get_settings)],
) -> GetHerdSummary:
    """Return a configured herd-summary use case."""
    return GetHerdSummary(
        SQLAlchemyWeighingRepository(uow.session),
        SQLAlchemyCattleRepository(uow.session),
        max_size=settings.max_page_size,
    )


async def get_weight_matrix_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
) -> GetWeightMatrix:
    """Return a configured weight-matrix use case."""
    return GetWeightMatrix(
        SQLAlchemyWeighingRepository(uow.session),
        SQLAlchemyCattleRepository(uow.session),
        clock,
    )


async def get_export_weight_comparison_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
) -> ExportWeightComparison:
    """Return a configured XLSX weight-comparison export use case."""
    matrix = GetWeightMatrix(
        SQLAlchemyWeighingRepository(uow.session),
        SQLAlchemyCattleRepository(uow.session),
        clock,
    )
    return ExportWeightComparison(matrix, build_weight_comparison_workbook)


def get_treatment_audit_store(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> SQLAlchemyAuditStore:
    """Bind treatment audits to the command session committed before response delivery."""
    return SQLAlchemyAuditStore(uow.session)


async def get_create_medication_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_treatment_audit_store, scope="function")],
) -> CreateMedication:
    """Return a configured medication-creation use case."""
    return CreateMedication(
        SQLAlchemyMedicationRepository(uow.session),
        RandomIdentifier(),
        clock,
        audit,
    )


async def get_list_medications_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> ListMedications:
    """Return a configured medication-list use case."""
    return ListMedications(SQLAlchemyMedicationRepository(uow.session))


async def get_get_medication_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> GetMedication:
    """Return a configured medication-detail use case."""
    return GetMedication(SQLAlchemyMedicationRepository(uow.session))


async def get_update_medication_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_treatment_audit_store, scope="function")],
) -> UpdateMedication:
    """Return a configured medication-update use case."""
    return UpdateMedication(SQLAlchemyMedicationRepository(uow.session), clock, audit)


async def get_create_treatment_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_treatment_audit_store, scope="function")],
) -> CreateTreatment:
    """Return a configured treatment-creation use case."""
    return CreateTreatment(
        SQLAlchemyTreatmentRepository(uow.session),
        SQLAlchemyMedicationRepository(uow.session),
        SQLAlchemyCattleRepository(uow.session),
        SQLAlchemyCattleStatusEventRepository(uow.session),
        RandomIdentifier(),
        clock,
        audit,
    )


async def get_update_treatment_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_treatment_audit_store, scope="function")],
) -> UpdateTreatment:
    """Return a configured treatment-correction use case."""
    return UpdateTreatment(
        SQLAlchemyTreatmentRepository(uow.session),
        SQLAlchemyMedicationRepository(uow.session),
        SQLAlchemyCattleStatusEventRepository(uow.session),
        RandomIdentifier(),
        clock,
        audit,
    )


async def get_delete_treatment_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    audit: Annotated[SQLAlchemyAuditStore, Depends(get_treatment_audit_store, scope="function")],
) -> DeleteTreatment:
    """Return a configured treatment-deletion use case."""
    return DeleteTreatment(SQLAlchemyTreatmentRepository(uow.session), clock, audit)


async def get_treatment_history_handler(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    settings: Annotated[Settings, Depends(get_settings)],
) -> GetTreatmentHistory:
    """Return a configured treatment-history use case."""
    return GetTreatmentHistory(
        SQLAlchemyTreatmentRepository(uow.session),
        SQLAlchemyCattleRepository(uow.session),
        limit=settings.max_page_size,
        default_size=settings.default_page_size,
    )


async def get_transaction_commands(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TransactionCommands:
    return TransactionCommands(
        transactions=SQLAlchemyTransactionRepository(uow.session),
        breeds=SQLAlchemyBreedRepository(uow.session),
        cattle=SQLAlchemyCattleRepository(uow.session),
        events=SQLAlchemyCattleStatusEventRepository(uow.session),
        audit=SQLAlchemyAuditStore(uow.session),
        idempotency=SQLAlchemyTransactionIdempotencyStore(
            uow.session,
            clock,
            ttl_seconds=settings.idempotency_ttl_seconds,
        ),
        identifier=RandomIdentifier(),
        clock=clock,
        uow=uow,
    )


async def get_transaction_queries(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TransactionQueries:
    return TransactionQueries(
        SQLAlchemyTransactionRepository(uow.session), max_page_size=settings.max_page_size
    )


def get_paged_queries(
    uow: Annotated[SQLAlchemyUnitOfWork, Depends(get_uow, scope="function")],
) -> PagedQueries:
    return PagedQueries(SQLAlchemyPageReader(uow.session), SQLAlchemyCattleRepository(uow.session))


def map_domain_error_to_http(exc: DomainError) -> HTTPException:
    """Translate a domain error to an HTTPException."""
    status_map = {
        "AUTHENTICATION_FAILED": status.HTTP_401_UNAUTHORIZED,
        "REFRESH_REUSE": status.HTTP_401_UNAUTHORIZED,
        "NOT_PERMITTED": status.HTTP_403_FORBIDDEN,
        "USER_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "EMAIL_IN_USE": status.HTTP_409_CONFLICT,
        "RATE_LIMITED": status.HTTP_429_TOO_MANY_REQUESTS,
        "BREED_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "CATTLE_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "CATTLE_NUMBER_CONFLICT": status.HTTP_409_CONFLICT,
        "TRANSACTION_CONFLICT": status.HTTP_409_CONFLICT,
        "TRANSACTION_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "REVERSAL_BLOCKED": status.HTTP_409_CONFLICT,
        "DUPLICATE_CATTLE_NUMBER_CONFIRMATION_REQUIRED": status.HTTP_409_CONFLICT,
        "BREED_IN_USE": status.HTTP_409_CONFLICT,
        "STALE_VERSION": status.HTTP_409_CONFLICT,
        "INVALID_LIFECYCLE_TRANSITION": status.HTTP_409_CONFLICT,
        "LIFECYCLE_DATE_CONFLICT": status.HTTP_409_CONFLICT,
        "MEDICATION_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "MEDICATION_NAME_CONFLICT": status.HTTP_409_CONFLICT,
        "TREATMENT_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "WEIGHING_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "DUPLICATE_DAILY_WEIGHING": status.HTTP_409_CONFLICT,
        "BATCH_VALIDATION_FAILED": status.HTTP_400_BAD_REQUEST,
        # Domain business validation (for example future dates) returns 400;
        # request-shape validation remains 422 through Pydantic parsing.
        "VALIDATION_ERROR": status.HTTP_400_BAD_REQUEST,
    }
    http_status = status_map.get(exc.code, status.HTTP_400_BAD_REQUEST)
    return HTTPException(status_code=http_status, detail=str(exc))


__all__ = [
    "security_scheme",
    "get_settings",
    "get_engine",
    "get_clock",
    "get_password_hasher",
    "get_token_service",
    "get_login_limiter",
    "get_uow",
    "get_current_user",
    "get_admin_context",
    "get_command_context",
    "get_login_handler",
    "get_refresh_handler",
    "get_logout_handler",
    "get_create_user_handler",
    "get_list_users_handler",
    "get_update_user_handler",
    "get_current_user_handler",
    "get_audit_store",
    "get_create_breed_handler",
    "get_list_breeds_handler",
    "get_get_breed_handler",
    "get_delete_breed_handler",
    "get_register_cattle_handler",
    "get_get_cattle_handler",
    "get_search_cattle_handler",
    "get_update_cattle_metadata_handler",
    "get_mark_cattle_dead_handler",
    "get_archive_cattle_handler",
    "get_cattle_history_handler",
    "get_create_weighing_handler",
    "get_create_weighing_batch_handler",
    "get_update_weighing_handler",
    "get_delete_weighing_handler",
    "get_change_weighing_group_date_handler",
    "get_delete_weighing_group_handler",
    "get_latest_weight_handler",
    "get_weighing_history_handler",
    "get_cattle_performance_handler",
    "get_grouped_summaries_handler",
    "get_herd_summary_handler",
    "get_weight_matrix_handler",
    "get_export_weight_comparison_handler",
    "get_create_medication_handler",
    "get_list_medications_handler",
    "get_get_medication_handler",
    "get_update_medication_handler",
    "get_create_treatment_handler",
    "get_update_treatment_handler",
    "get_delete_treatment_handler",
    "get_treatment_history_handler",
    "map_domain_error_to_http",
]
