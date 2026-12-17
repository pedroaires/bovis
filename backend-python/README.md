# Bovis Backend (Python)

FastAPI replacement backend for the Bovis farm management application.

## Project status

This is a clean replacement for the previous Spring backend. It defines a new
English `/api/v1` contract and a new PostgreSQL schema. It is intentionally
incompatible with the existing Vue frontend and Java backend; a separate
frontend adaptation change will follow.

Development data is disposable. SQLAlchemy creates the schema for an empty
database, and an explicit guarded reset command recreates it after model
changes. Alembic is deferred until the model stabilizes.

## Current capabilities

- User login, rotating refresh sessions, and administrator account management.
- Explicit breed and cattle registries with permanent IDs, reusable numbers,
  lifecycle history, and independent archival.
- Independent weighings, atomic batches, complete paginated daily summaries,
  performance calculations, matrix reports, and XLSX export.
- Medication catalog and structured, auditable treatments.
- Posted purchase/sale transactions, immutable pricing snapshots, idempotency,
  duplicate-number confirmation, and compensating reversal.
- Request correlation, structured redacted logs, problem-detail errors, and
  liveness/readiness endpoints.

See the [API usage guide](docs/api-usage.md), [identity guide](docs/identity.md),
[cattle registry guide](docs/cattle-registry.md),
[weighing and performance guide](docs/weighing-performance.md),
[treatment guide](docs/treatments.md), and
[transaction pricing guide](docs/transaction-formulas.md).

## Package boundaries

```
src/bovis
├── domain          # Pure Python entities, value objects, policies, errors
├── application     # Use cases and ports (protocols)
├── infrastructure  # SQLAlchemy, security, logging adapters
└── api             # FastAPI routers, middleware, schemas
```

Dependency direction is inward: `api` -> `application` -> `domain`, and
`infrastructure` implements application ports. Application use cases work with
domain entities, never SQLAlchemy rows. Repositories map both reads and writes;
mutating use cases explicitly save changes before the unit of work commits.
ORM classes contain storage mappings only, not a second implementation of
business behavior. Lifecycle history is stored separately as append-only events.

API presenters own response serialization; audit snapshots are a separate
application representation. The static architecture check rejects framework
and infrastructure imports in the business layers.

## Configuration

Copy `.env.example` to `.env` and fill in real secrets. Required variables are
documented in `.env.example`. Never commit `.env`.

## Local commands

All commands run from the `backend-python/` directory.

```bash
# Install dependencies (including dev and test groups)
uv sync --all-groups

# Static quality checks
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run python scripts/check_architecture.py src

# Unit tests (no PostgreSQL required)
uv run pytest

# Run all quality checks in sequence
uv run ruff check . \
  && uv run ruff format --check . \
  && uv run mypy src \
  && uv run python scripts/check_architecture.py src \
  && uv run pytest

# Start the service (requires BOVIS_DATABASE_URL and PostgreSQL)
uv run python -m bovis serve

# Create example development records (requires an active administrator)
uv run python -m bovis seed-demo

# Reset the development schema after model changes
# Requires BOVIS_ENVIRONMENT=development and BOVIS_ALLOW_SCHEMA_RESET=true
uv run python -m bovis reset --yes
```

`seed-demo` creates sample breeds, approximately 20 cattle, purchase/sale
transactions using both pricing models, historical weighings, medications, and
treatments using the normal application rules. It only runs in development,
requires an administrator created with `bootstrap-admin`, and can be repeated
without duplicating its demo records. It never resets or deletes data.

## Disposable schema lifecycle

Development data is intentionally disposable. SQLAlchemy creates the schema for
an empty database on startup. When model metadata no longer matches an existing
development schema, use the guarded reset command instead of a migration tool.

- Set `BOVIS_ALLOW_SCHEMA_RESET=true` only in development.
- Run `uv run python -m bovis reset --yes` to drop and recreate all backend
  tables from current metadata.
- The reset command refuses to run in production or without `--yes`.
- Alembic is deferred until the model stabilizes.

See `docs/persistence-and-runtime.md` for the full schema-change workflow.
See [deferred verification](docs/deferred-verification.md) for the PostgreSQL,
HTTP, concurrency, performance, migration, security-hardening, and end-to-end
work that remains unverified. Passing unit tests do not establish production
readiness.

## Health endpoints

Unauthenticated health endpoints are available at:

- `GET /health/live` — process liveness.
- `GET /health/ready` — checks the configured PostgreSQL connection and reports
  not ready when the database is unavailable. The production-style `serve`
  command creates missing schema tables at startup.

## OpenAPI

When `BOVIS_EXPOSE_OPENAPI=true`, the interactive documentation is available at
`/docs` and the schema at `/openapi.json`. Disable it in production by setting
`BOVIS_EXPOSE_OPENAPI=false`.

The reviewed contract is committed as [`docs/openapi.json`](docs/openapi.json).
It is generated from the application and a unit test fails when it drifts, so
it can be treated as the frontend reference while the service is not running.
Shared pagination, idempotency, version, and error conventions are described in
[Shared API Conventions](docs/api-conventions.md). Request and response examples
for every operation, validated against the generated schemas, are in
[Backend API Usage](docs/api-usage.md).

## Medication and treatment

The authenticated medication catalog and independent treatment records are
documented in [Medication And Treatment](docs/treatments.md), including
correction, audited physical deletion, and paginated cattle history.

## Exclusions

This change intentionally does **not** include:

- Alembic or durable schema migrations.
- Database integration tests.
- HTTP integration tests.
- Frontend compatibility.
- Production deployment or cutover tooling.
- PostgreSQL-backed verification of repository constraints, locking, and
  concurrent idempotency behavior.
- End-to-end workflow and deployed security-hardening verification.

Review the [OpenAPI document](docs/openapi.json) as the English frontend
contract; no legacy Java/Spring routes or compatibility layer are provided.
