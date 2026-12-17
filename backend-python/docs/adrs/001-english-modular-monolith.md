# ADR 001: English Modular Monolith with Inward Dependencies

## Status

Accepted

## Context

The farm operates as a single organization with one transactional data store. A
new backend is needed to replace the existing Spring application. We must decide
on the overall runtime shape and dependency direction before implementing domain
behavior.

## Decision

Build one cohesive FastAPI modular monolith in `backend-python/` using Python
3.12+, uv, FastAPI, Pydantic v2, async SQLAlchemy 2, asyncpg, and Uvicorn.

Organize `src/bovis` into:

- `domain`: pure Python entities, value objects, policies, and domain errors.
- `application`: use cases that depend on repository, unit-of-work, clock,
  token, password, and identifier ports defined as protocols.
- `infrastructure`: SQLAlchemy and security library implementations of the
  ports.
- `api`: FastAPI routers that translate HTTP input and output only.

All source identifiers, package names, table and column names, routes, schemas,
fields, enums, error codes, generated messages, logs, and backend documentation
use English.

## Consequences

- Domain rules are independent of FastAPI, SQLAlchemy, and PostgreSQL.
- The project can evolve as one deployable unit without distributed-system
  complexity.
- Inward dependencies make unit testing with fakes straightforward.
- The frontend will need a separate adaptation change to consume the new
  English API.

## Alternatives Considered

- **Porting Java classes** was rejected because it would preserve accidental
  entity relationships and controller-driven behavior.
- **Sharing SQLAlchemy models directly with the domain** was rejected for this
  phase because pure entities and fake repositories make test-first domain work
  clearer and faster.
- **Microservices** were rejected because one farm and one transactional data
  store do not justify distributed boundaries.
