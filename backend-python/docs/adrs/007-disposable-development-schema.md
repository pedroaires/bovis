# ADR 007: Disposable Development Schema

## Status

Accepted

## Context

The domain model is expected to change frequently during initial development.
Requiring durable schema upgrades from the first commit would slow redesign and
create migration history for data that is intentionally throwaway.

## Decision

Use SQLAlchemy metadata to define the PostgreSQL schema. Development startup
runs `create_all` to create missing tables for an empty database. A backend CLI
reset command drops and recreates backend-owned tables from current metadata.
The reset command requires explicit confirmation and a non-production
environment flag; production mode refuses reset. Alembic is deferred until the
model stabilizes.

## Consequences

- Developers can iterate on the model quickly.
- Development data is explicitly disposable.
- Production-like environments will need a separate stabilization change that
  introduces durable migrations before durable data is stored.

## Alternatives Considered

- **Alembic from the first commit** was deferred because frequent model redesign
  would create migration maintenance without valuable retained data.
- **Automatic drop/create on every startup** was rejected because ordinary
  process restarts should not unexpectedly erase development data.
- **Handwritten SQL initialization** was rejected because it would duplicate
  SQLAlchemy metadata.
