"""CLI entry point for the Bovis backend.

Subcommands:
    serve            Start the uvicorn server (default).
    reset            Drop and recreate the development schema.
    bootstrap-admin  Create the first administrator account.
    seed-demo        Create repeat-safe development records for trying the app.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

import uvicorn

from bovis.api.main import create_app
from bovis.application.identity import BootstrapFirstAdmin
from bovis.config import Settings, load_settings
from bovis.domain.identity import FirstAdminAlreadyExistsError
from bovis.infrastructure.adapters.clock import SystemClock
from bovis.infrastructure.adapters.security import PwdlibPasswordHasher
from bovis.infrastructure.database import reset_database
from bovis.infrastructure.database.demo_seed import (
    require_development_environment,
    seed_demo_data,
)
from bovis.infrastructure.database.identity_repositories import (
    SQLAlchemyUserRepository,
)
from bovis.infrastructure.database.session import (
    create_async_engine_from_settings,
    create_session_factory,
)
from bovis.infrastructure.database.startup import create_database_readiness_checker
from bovis.infrastructure.fakes.identifier import DeterministicIdentifier


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m bovis",
        description="Bovis backend CLI",
    )
    subparsers = parser.add_subparsers(dest="command")

    serve_parser = subparsers.add_parser("serve", help="start the uvicorn server")
    serve_parser.add_argument("--host", default="0.0.0.0")
    serve_parser.add_argument("--port", type=int, default=8000)

    reset_parser = subparsers.add_parser(
        "reset",
        help="drop and recreate the development schema",
    )
    reset_parser.add_argument(
        "--yes",
        action="store_true",
        help="confirm the destructive reset",
    )

    bootstrap_parser = subparsers.add_parser(
        "bootstrap-admin",
        help="create the first administrator account",
    )
    bootstrap_parser.add_argument("--email", required=True, help="administrator email")
    bootstrap_parser.add_argument(
        "--display-name",
        required=True,
        help="administrator display name",
    )
    bootstrap_parser.add_argument(
        "--password",
        default=os.environ.get("BOVIS_BOOTSTRAP_PASSWORD"),
        help="administrator password (or set BOVIS_BOOTSTRAP_PASSWORD)",
    )
    bootstrap_parser.add_argument(
        "--if-missing",
        action="store_true",
        help="succeed without changes when any user account already exists",
    )

    subparsers.add_parser(
        "seed-demo",
        help="create repeat-safe development records for trying the app",
    )

    return parser


def _serve(settings: Settings) -> None:
    engine = create_async_engine_from_settings(settings)
    readiness_checker = create_database_readiness_checker(engine)
    app = create_app(
        settings,
        engine=engine,
        readiness_checker=readiness_checker,
    )
    uvicorn.run(app, host="0.0.0.0", port=8000)


async def _reset(settings: Settings, *, confirmed: bool) -> None:
    engine = create_async_engine_from_settings(settings)
    try:
        await reset_database(engine, settings, confirmed=confirmed)
        print("Schema reset complete.")
    finally:
        await engine.dispose()


async def _bootstrap_admin(
    settings: Settings,
    *,
    email: str,
    display_name: str,
    password: str,
    if_missing: bool = False,
) -> None:
    """Create the first administrator account.

    The operation is refused when any user already exists, unless ``if_missing``
    requests a repeat-safe no-op for local Compose startup.
    """
    if not password:
        print(
            "Error: password is required. Provide --password or set BOVIS_BOOTSTRAP_PASSWORD.",
            file=sys.stderr,
        )
        sys.exit(2)

    engine = create_async_engine_from_settings(settings)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            users = SQLAlchemyUserRepository(session)
            handler = BootstrapFirstAdmin(
                users,
                PwdlibPasswordHasher(),
                DeterministicIdentifier(start=1),
                SystemClock(),
            )
            try:
                user = await handler(email=email, display_name=display_name, password=password)
            except FirstAdminAlreadyExistsError:
                if not if_missing:
                    raise
                await session.rollback()
                print("An administrator already exists; skipping bootstrap.")
            else:
                await session.commit()
                print(f"Created first administrator: {user.email} (id={user.id})")
            finally:
                await session.close()
    finally:
        await engine.dispose()


async def _seed_demo(settings: Settings) -> None:
    """Create development demo records without deleting existing data."""
    require_development_environment(settings)
    engine = create_async_engine_from_settings(settings)
    try:
        summary = await seed_demo_data(engine, settings)
        print(summary.format())
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    settings = load_settings()

    command = args.command
    if command is None or command == "serve":
        _serve(settings)
        return 0

    if command == "reset":
        asyncio.run(_reset(settings, confirmed=args.yes))
        return 0

    if command == "bootstrap-admin":
        asyncio.run(
            _bootstrap_admin(
                settings,
                email=args.email,
                display_name=args.display_name,
                password=args.password,
                if_missing=args.if_missing,
            ),
        )
        return 0

    if command == "seed-demo":
        asyncio.run(_seed_demo(settings))
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
