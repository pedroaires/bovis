# Persistence And Runtime

This document describes the disposable PostgreSQL schema, persistence adapters,
development startup behavior, guarded reset command, and health endpoints.

## Schema ownership

The backend owns all tables in its configured PostgreSQL database. The schema is
defined by SQLAlchemy ORM mappings in
`src/bovis/infrastructure/database/models.py`. Table and column names use
English identifiers that match the domain model documented in
`docs/domain-model.md`.

## Tables

| Table | Purpose |
| --- | --- |
| `users` | Authenticated accounts with normalized email and administrator flag. |
| `refresh_sessions` | Rotating refresh-token sessions stored as hashes. |
| `breeds` | Explicit breed catalog. |
| `cattle` | Retained animal records with permanent identity and reusable operational number. |
| `cattle_status_events` | Append-only lifecycle transitions. |
| `weighings` | Independent cattle weight measurements, unique per cattle and date. |
| `medications` | Explicit medication catalog. |
| `treatments` | Structured cattle treatment records. |
| `treatment_items` | Medication administrations within a treatment. |
| `transactions` | Atomic posted commercial operations. |
| `transaction_items` | Immutable commercial snapshots per cattle. |
| `idempotency_records` | Stored idempotency results scoped to user and operation. |
| `audit_events` | Durable evidence of committed material commands. |

## Cattle-number lookup

The non-unique `ix_cattle_number` index supports number lookups. Numbers are
labels, not identity; explicitly confirmed operational duplicates are allowed.
Registration, purchase, and sale reversal enforce confirmation in application
policy. Permanent cattle IDs remain unique.

Existing disposable databases with `ix_cattle_operational_number` require the
guarded reset below: `create_all()` will not remove the old unique index.
Reset destroys development data; no migration is provided or run automatically.

Generated primary keys and their foreign keys use PostgreSQL `BIGINT` to match
the 64-bit identifier generator. Actor and audit entity references also use
`BIGINT`. Older disposable schemas with `INTEGER` IDs require the same guarded
reset before using these mappings.

## Development startup

When the service is started with an async engine, the application lifespan runs
`metadata.create_all()` to create missing tables for an empty database. It does
not alter or migrate an existing incompatible schema. If the existing schema is
outdated, use the reset workflow.

## Guarded reset

The reset command drops and recreates all backend-owned tables from current
metadata. It is refused unless every guard passes:

1. `BOVIS_ENVIRONMENT` is not `production`.
2. `BOVIS_ALLOW_SCHEMA_RESET` is `true`.
3. The `--yes` flag is supplied on the command line.

Usage:

```bash
uv run python -m bovis reset --yes
```

Production refusal happens before any destructive SQL is issued.

## Schema-change workflow

1. Edit the SQLAlchemy mappings in `src/bovis/infrastructure/database/models.py`.
2. Run unit tests: `uv run pytest`.
3. Run quality checks: `uv run ruff check .`, `uv run ruff format --check .`,
   `uv run mypy src`, `uv run python scripts/check_architecture.py src`.
4. Ensure `BOVIS_ALLOW_SCHEMA_RESET=true` in your local `.env`.
5. Run `uv run python -m bovis reset --yes` to recreate the local schema.
6. Restart the service: `uv run python -m bovis serve`.

## No Alembic

Alembic is not installed or configured in this change. Migration tooling will be
introduced in a later change after the domain model and constraints stabilize.
Until then, development data is disposable and model changes require reset.

## Persistence adapters

Entity repositories return plain domain dataclasses, not tracked SQLAlchemy rows.
Changing an entity does not persist it implicitly: a mutating use case calls
`save(entity)` on its repository before the unit of work exits. The adapter keeps
the loaded row and original version baseline so SQLAlchemy can detect stale
updates when flushing. Version changes remain owned by the domain operation,
not by the mapper. Date corrections and treatment-item replacements are copied
explicitly during save.

Lifecycle events are staged independently. Cattle row locks are requested through
the cattle repository; transaction posting and reversal then use domain cattle
transitions and explicit saves in the same unit of work.

- `SQLAlchemyAuditStore` appends domain `AuditEvent` values to the
  `audit_events` table without committing the session.
- `SQLAlchemyIdempotencyStore` stores and retrieves idempotency records within
  the business transaction. Reusing a key with a different payload raises
  `IdempotencyConflictError`.

Both adapters receive the shared async session from the unit of work and rely on
it for commit and rollback.

## Unit of work

`SQLAlchemyUnitOfWork` owns the async session and is the only component that
commits or rolls back. Repositories receive the session but never call commit.
The unit of work also records lock-request intent so that higher-level tests can
verify sorted resource locking.

## Health endpoints

- `GET /health/live` returns `{ "status": "ok" }` while the process is running.
- `GET /health/ready` returns `{ "status": "ok" }` when the configured database
  readiness checker succeeds, or `{ "status": "not_ready" }` when PostgreSQL is
  unreachable. The default checker reports ok so the application can be inspected
  without a database.

## Deferred verification

The following are explicitly deferred to later changes:

- Real PostgreSQL constraint and locking behavior.
- Repository integration tests.
- HTTP contract tests.
- Concurrency, performance, and migration tests.
- Production security hardening and end-to-end workflows.
