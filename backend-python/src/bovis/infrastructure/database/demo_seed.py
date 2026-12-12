"""Repeat-safe development data for trying the application."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any, TypedDict
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncEngine

from bovis.application.cattle import CreateBreed, RegisterCattleDirectly
from bovis.application.context import CommandContext
from bovis.application.transaction import TransactionCommands
from bovis.application.weighing import CreateWeighingBatch
from bovis.config import Environment, Settings
from bovis.domain.cattle import Cattle
from bovis.domain.identity import User
from bovis.domain.transaction import PricingModel
from bovis.infrastructure.adapters.audit import SQLAlchemyAuditStore
from bovis.infrastructure.adapters.clock import SystemClock
from bovis.infrastructure.adapters.identifier import RandomIdentifier
from bovis.infrastructure.adapters.transaction_idempotency import (
    SQLAlchemyTransactionIdempotencyStore,
)
from bovis.infrastructure.database.cattle_repositories import (
    SQLAlchemyBreedRepository,
    SQLAlchemyCattleRepository,
    SQLAlchemyCattleStatusEventRepository,
)
from bovis.infrastructure.database.identity_repositories import SQLAlchemyUserRepository
from bovis.infrastructure.database.session import create_session_factory
from bovis.infrastructure.database.startup import create_database_schema
from bovis.infrastructure.database.transaction_repositories import (
    SQLAlchemyTransactionRepository,
)
from bovis.infrastructure.database.unit_of_work import SQLAlchemyUnitOfWork
from bovis.infrastructure.database.weighing_repositories import SQLAlchemyWeighingRepository


class _PurchasedCattle(TypedDict):
    cattle_number: str
    breed: str
    birth_days_ago: int
    weight: Decimal
    unit_price: Decimal


DEMO_BREEDS = (
    ("nelore", "Nelore"),
    ("angus", "Angus"),
)

PURCHASED_CATTLE: tuple[_PurchasedCattle, ...] = (
    {
        "cattle_number": "DEMO-P001",
        "breed": "nelore",
        "birth_days_ago": 540,
        "weight": Decimal("342"),
        "unit_price": Decimal("8.25"),
    },
    {
        "cattle_number": "DEMO-P002",
        "breed": "angus",
        "birth_days_ago": 510,
        "weight": Decimal("318"),
        "unit_price": Decimal("9.10"),
    },
    {
        "cattle_number": "DEMO-P003",
        "breed": "nelore",
        "birth_days_ago": 570,
        "weight": Decimal("365"),
        "unit_price": Decimal("8.00"),
    },
)

DIRECTLY_REGISTERED_CATTLE: tuple[tuple[str, str, int, str], ...] = (
    ("DEMO-D001", "nelore", 620, "Young breeding animal"),
    ("DEMO-D002", "angus", 590, "Recently transferred to the herd"),
    ("DEMO-D003", "nelore", 650, "Healthy and growing"),
    ("DEMO-D004", "angus", 610, "Good body condition"),
    ("DEMO-D005", "nelore", 680, "Example animal for the sale workflow"),
)

WEIGHING_DAYS_AGO = (90, 45, 7)
WEIGHT_START_KG = Decimal("290")
WEIGHT_STEP_PER_ANIMAL_KG = Decimal("13")
WEIGHT_STEP_PER_DATE_KG = Decimal("21")


class DemoSeedNotAllowedError(RuntimeError):
    """Raised when demo data is requested outside a development environment."""


class DemoSeedAdminRequiredError(RuntimeError):
    """Raised when no active administrator is available to own audit events."""


@dataclass(frozen=True)
class DemoSeedSummary:
    """Counts of records created by one seed invocation."""

    breeds: int = 0
    cattle: int = 0
    purchase_transactions: int = 0
    sale_transactions: int = 0
    weighings: int = 0

    def format(self) -> str:
        """Return a short CLI-friendly summary."""
        return (
            "Demo data ready: "
            f"{self.breeds} breed(s), {self.cattle} cattle, "
            f"{self.purchase_transactions} purchase transaction(s), "
            f"{self.sale_transactions} sale transaction(s), and "
            f"{self.weighings} weighing(s) created. "
            "Existing records were left unchanged."
        )


def require_development_environment(settings: Settings) -> None:
    """Refuse demo-data writes unless the runtime is explicitly development."""
    if settings.environment != Environment.DEVELOPMENT:
        raise DemoSeedNotAllowedError(
            "demo data can only be seeded when BOVIS_ENVIRONMENT=development",
        )


def _context(actor: User) -> CommandContext:
    return CommandContext(actor_id=actor.id, request_id=f"demo-seed-{uuid4()}")


async def _find_cattle(
    cattle_repository: SQLAlchemyCattleRepository,
    cattle_number: str,
) -> Cattle | None:
    matches = await cattle_repository.search(cattle_number=cattle_number)
    return matches[0] if matches else None


def _purchase_idempotency_key(numbers: list[str]) -> str:
    """Build a stable key for the specific missing purchase items."""
    suffix = "-".join(sorted(numbers))
    return f"demo-seed-purchase-v1-{suffix}"


async def seed_demo_data(engine: AsyncEngine, settings: Settings) -> DemoSeedSummary:
    """Create a small, repeat-safe data set using normal application use cases.

    The command creates the current schema if needed, but never drops data.
    Existing records with the reserved ``DEMO-`` cattle numbers are reused.
    """
    require_development_environment(settings)
    await create_database_schema(engine)

    session_factory = create_session_factory(engine)
    clock = SystemClock()
    identifiers = RandomIdentifier()
    summary = DemoSeedSummary()

    async with SQLAlchemyUnitOfWork(session_factory) as uow:
        users = SQLAlchemyUserRepository(uow.session)
        actor = next(
            (user for user in await users.list() if user.active and user.is_admin),
            None,
        )
        if actor is None:
            raise DemoSeedAdminRequiredError(
                "no active administrator exists; run bootstrap-admin before seed-demo",
            )

        breeds = SQLAlchemyBreedRepository(uow.session)
        cattle = SQLAlchemyCattleRepository(uow.session)
        events = SQLAlchemyCattleStatusEventRepository(uow.session)
        weighings = SQLAlchemyWeighingRepository(uow.session)
        audit = SQLAlchemyAuditStore(uow.session)

        create_breed = CreateBreed(breeds, identifiers, clock, audit)
        breed_ids: dict[str, int] = {}
        breeds_created = 0
        for name, display_name in DEMO_BREEDS:
            existing_breed = await breeds.get_by_name(name)
            if existing_breed is None:
                breed = await create_breed(
                    _context(actor),
                    name=name,
                    display_name=display_name,
                )
                breeds_created += 1
            else:
                breed = existing_breed
            breed_ids[name] = breed.id
        summary = DemoSeedSummary(breeds=breeds_created)

        transaction_commands = TransactionCommands(
            transactions=SQLAlchemyTransactionRepository(uow.session),
            breeds=breeds,
            cattle=cattle,
            events=events,
            audit=audit,
            idempotency=SQLAlchemyTransactionIdempotencyStore(
                uow.session,
                clock,
                ttl_seconds=settings.idempotency_ttl_seconds,
            ),
            identifier=identifiers,
            clock=clock,
            uow=uow,
        )

        today = clock.current_date()
        purchase_date = today - timedelta(days=120)
        missing_purchase_items: list[dict[str, Any]] = []
        for item in PURCHASED_CATTLE:
            existing_animal = await _find_cattle(cattle, item["cattle_number"])
            if existing_animal is None:
                missing_purchase_items.append(
                    {
                        "cattle_number": item["cattle_number"],
                        "breed_id": breed_ids[item["breed"]],
                        "birth_date": today - timedelta(days=item["birth_days_ago"]),
                        "notes": "Created by the Bovis development demo seeder.",
                        "commercial_weight": item["weight"],
                        "unit_price": item["unit_price"],
                    },
                )

        purchase_transactions_created = 0
        cattle_created = 0
        if missing_purchase_items:
            await transaction_commands.purchase(
                _context(actor),
                idempotency_key=_purchase_idempotency_key(
                    [item["cattle_number"] for item in missing_purchase_items],
                ),
                transaction_date=purchase_date,
                pricing_model=PricingModel.BY_WEIGHT,
                counterparty="Demo livestock market",
                description="DEMO: initial purchase used for application walkthrough",
                adjustment=Decimal("0"),
                items=missing_purchase_items,
            )
            purchase_transactions_created = 1
            cattle_created += len(missing_purchase_items)
            await uow.session.flush()

        register_cattle = RegisterCattleDirectly(
            breeds,
            cattle,
            events,
            identifiers,
            clock,
            audit,
        )
        for cattle_number, breed_name, age_days, notes in DIRECTLY_REGISTERED_CATTLE:
            existing_animal = await _find_cattle(cattle, cattle_number)
            if existing_animal is not None:
                continue
            await register_cattle(
                _context(actor),
                cattle_number=cattle_number,
                breed_id=breed_ids[breed_name],
                registration_date=today - timedelta(days=150),
                birth_date=today - timedelta(days=age_days),
                notes=f"DEMO: {notes}",
            )
            cattle_created += 1

        await uow.session.flush()
        cattle_records: list[Cattle] = []
        for item in PURCHASED_CATTLE:
            record = await _find_cattle(cattle, item["cattle_number"])
            if record is not None:
                cattle_records.append(record)
        for cattle_number, _breed, _age_days, _notes in DIRECTLY_REGISTERED_CATTLE:
            record = await _find_cattle(cattle, cattle_number)
            if record is not None:
                cattle_records.append(record)

        create_weighings = CreateWeighingBatch(
            weighings,
            cattle,
            events,
            identifiers,
            clock,
            audit,
        )
        weighings_created = 0
        for date_index, days_ago in enumerate(WEIGHING_DAYS_AGO):
            recorded_date = today - timedelta(days=days_ago)
            missing_items = []
            for animal_index, animal in enumerate(cattle_records):
                if await weighings.get_by_cattle_and_date(animal.id, recorded_date) is not None:
                    continue
                weight = (
                    WEIGHT_START_KG
                    + WEIGHT_STEP_PER_ANIMAL_KG * animal_index
                    + WEIGHT_STEP_PER_DATE_KG * date_index
                )
                missing_items.append(
                    {
                        "cattle_id": animal.id,
                        "weight": weight,
                        "recorded_date": recorded_date,
                        "description": "DEMO: regular herd weighing",
                    },
                )
            if missing_items:
                created = await create_weighings(_context(actor), items=missing_items)
                weighings_created += len(created)
                await uow.session.flush()

        sale_number = "DEMO-D005"
        sale_cattle = await _find_cattle(cattle, sale_number)
        sale_transactions_created = 0
        if sale_cattle is not None and sale_cattle.is_operational():
            await transaction_commands.sale(
                _context(actor),
                idempotency_key="demo-seed-sale-v1",
                transaction_date=today,
                pricing_model=PricingModel.BY_WEIGHT,
                counterparty="Demo livestock buyer",
                description="DEMO: example sale used for application walkthrough",
                adjustment=Decimal("0"),
                items=[
                    {
                        "cattle_id": sale_cattle.id,
                        "commercial_weight": Decimal("465"),
                        "unit_price": Decimal("9.50"),
                    },
                ],
            )
            sale_transactions_created = 1

        summary = DemoSeedSummary(
            breeds=summary.breeds,
            cattle=cattle_created,
            purchase_transactions=purchase_transactions_created,
            sale_transactions=sale_transactions_created,
            weighings=weighings_created,
        )

    return summary


__all__ = [
    "DemoSeedAdminRequiredError",
    "DemoSeedNotAllowedError",
    "DemoSeedSummary",
    "require_development_environment",
    "seed_demo_data",
]
