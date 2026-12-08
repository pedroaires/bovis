# ADR 002: Pure Domain and Application Boundaries

## Status

Accepted

## Context

Business rules must outlive the current web framework and persistence library.
We need clear boundaries so that domain logic can be tested without a database
or HTTP server.

## Decision

Keep the domain layer free of FastAPI, SQLAlchemy, and PostgreSQL imports.
Application use cases depend only on protocol (typing.Protocol) ports:
repository, unit of work, clock, identifier generation, password hashing, token
signing, and idempotency storage. Infrastructure adapters implement those
ports. FastAPI routers translate HTTP schemas to application commands and
query objects but contain no business rules and no direct session access.

## Consequences

- Unit tests can replace every infrastructure boundary with deterministic
  fakes.
- Business logic is expressed in plain Python and is portable across frameworks.
- A small amount of mapping code is required between domain, application, and
  API models.

## Alternatives Considered

- **Allowing FastAPI or SQLAlchemy imports in application use cases** was
  rejected because it couples command behavior to transport and persistence
  details and complicates testing.
- **Sharing SQLAlchemy models with domain entities** was rejected because
  persistence concerns (relationships, lazy loading, column types) leak into
  business rules.
