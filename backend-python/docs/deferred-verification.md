# Deferred Verification

The current 762-test suite verifies pure domain and application behavior with
in-memory fakes, checks SQLAlchemy metadata and compiled query shapes, inspects
OpenAPI, and validates documented payloads against Pydantic. It does **not**
establish that PostgreSQL, a running HTTP server, or a production deployment
behaves correctly. Passing unit tests must not be reported as completion of any
item below.

## PostgreSQL integration

- Execute schema creation and reset against supported PostgreSQL versions and
  verify every constraint and index in a real database.
- Verify foreign keys, uniqueness, cascades, check constraints, numeric
  precision, JSON persistence, timestamp behavior, and query plans.
- Verify cattle number lookup and duplicate confirmation under concurrent
  registrations and purchases.
- Verify sale/reversal row locking, sorted lock order, deadlock avoidance,
  concurrent idempotency claims, replay expiration, and transaction rollback.
- Verify repository projections, filtering, pagination counts, aggregate
  completeness, and eager-loading behavior against populated PostgreSQL data.

## HTTP contract and security

- Exercise request parsing, response serialization, authentication, admin
  authorization, CORS, error bodies, request IDs, and readiness with a real
  ASGI client and a running service.
- Verify duplicate warnings and other conflict payloads over HTTP, including
  response headers and `application/problem+json` media types.
- Verify refresh-token reuse revocation persists across the `401` response and
  across process restart.
- Assess login throttling across workers, key rotation, secret management,
  token expiry, password policy, and sensitive-data redaction in deployed logs.

## Operational and performance readiness

- Load-test search, grouped summaries, matrix and XLSX reports, transaction
  detail, and large cattle histories; inspect PostgreSQL execution plans and
  memory use.
- Verify backup, restore, monitoring, alerting, deployment, shutdown, and
  failure recovery procedures.
- Introduce and test Alembic migrations before retaining or upgrading durable
  environments. The current schema reset is destructive and development-only.
- Complete end-to-end herd workflows, frontend compatibility and accessibility,
  and production cutover/recovery exercises.

This list is a set of required future verification activities, not a claim that
they have been run. In particular, compiled SQL and fake-unit-of-work assertions
are inspection aids, not substitutes for database constraints, locking, or
concurrency tests.
