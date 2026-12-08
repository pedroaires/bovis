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

Domain dataclasses are the concrete business entities at these boundaries;
there is no parallel entity protocol that SQLAlchemy rows also implement.
Repository adapters convert rows to entities on reads and copy explicitly saved
entity changes back to tracked rows on writes. Mutating use cases must call
`save` rather than depend on SQLAlchemy dirty tracking of objects returned by
repositories. The unit of work still owns the transaction and final commit.

SQLAlchemy models contain mappings, constraints, and relationships only. Their
methods do not duplicate domain behavior. Cattle transitions return separate
append-only lifecycle events; loading an animal does not load its entire history.
Sale and reversal lock cattle through the cattle repository in the same business
transaction, apply domain transitions, and explicitly save the changed entities.

Audit snapshots belong to the application boundary and public response
serialization belongs to API presenters. Neither is an entity method, and
credential fields are excluded explicitly rather than relying on generic
dataclass serialization.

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
