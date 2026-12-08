"""Authenticated commercial API. Application use cases own all business rules."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from bovis.application.context import CommandContext
from bovis.application.transaction import TransactionCommands, TransactionQueries
from bovis.domain.transaction import TransactionOperation, TransactionState

from ..conventions import IdempotencyKey, PageParams
from ..dependencies import (
    get_command_context,
    get_transaction_commands,
    get_transaction_queries,
)
from ..schemas.transaction import (
    PurchaseRequest,
    ReversalRequest,
    SaleRequest,
    TransactionMetadataRequest,
    TransactionPage,
    TransactionResponse,
)

router = APIRouter(
    prefix="/api/v1/transactions",
    tags=["transactions"],
    dependencies=[Depends(get_command_context)],
)
Context = Annotated[CommandContext, Depends(get_command_context)]
Commands = Annotated[TransactionCommands, Depends(get_transaction_commands, scope="function")]
Queries = Annotated[TransactionQueries, Depends(get_transaction_queries, scope="function")]


@router.post("/purchases", response_model=TransactionResponse, status_code=201)
async def purchase(
    request: PurchaseRequest, context: Context, commands: Commands, idempotency_key: IdempotencyKey
) -> dict[str, Any]:
    """Post a purchase atomically. Commercial weights never create weighings."""
    return await commands.purchase(context, idempotency_key=idempotency_key, **request.model_dump())


@router.post("/sales", response_model=TransactionResponse, status_code=201)
async def sale(
    request: SaleRequest, context: Context, commands: Commands, idempotency_key: IdempotencyKey
) -> dict[str, Any]:
    """Post a sale for distinct permanent cattle IDs with server-calculated totals."""
    return await commands.sale(context, idempotency_key=idempotency_key, **request.model_dump())


@router.get("", response_model=TransactionPage)
async def list_transactions(
    queries: Queries,
    pagination: PageParams,
    operation: TransactionOperation | None = None,
    state: TransactionState | None = None,
) -> dict[str, Any]:
    """Bounded summaries ordered by transaction date then ID, descending."""
    return await queries.list(
        page=pagination.page,
        size=pagination.size,
        operation=operation,
        state=state,
    )


@router.get("/{transaction_id}", response_model=TransactionResponse)
async def detail(transaction_id: int, queries: Queries) -> dict[str, Any]:
    """Return retained snapshots and reversal links, without aggregate cattle histories."""
    return await queries.detail(transaction_id)


@router.patch("/{transaction_id}/metadata", response_model=TransactionResponse)
async def metadata(
    transaction_id: int,
    request: TransactionMetadataRequest,
    context: Context,
    commands: Commands,
) -> dict[str, Any]:
    """Only counterparty and description are correctable, using the current version."""
    return await commands.correct_metadata(
        context,
        transaction_id=transaction_id,
        **request.model_dump(),
        update_description="description" in request.model_fields_set,
    )


@router.post("/{transaction_id}/reversals", response_model=TransactionResponse, status_code=201)
async def reverse(
    transaction_id: int,
    request: ReversalRequest,
    context: Context,
    commands: Commands,
    idempotency_key: IdempotencyKey,
) -> dict[str, Any]:
    """Append a linked compensating record; never delete or alter original items."""
    return await commands.reverse(
        context,
        transaction_id=transaction_id,
        idempotency_key=idempotency_key,
        **request.model_dump(),
    )
