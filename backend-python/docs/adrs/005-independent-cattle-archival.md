# ADR 005: Independent Cattle Archival

## Status

Accepted

## Context

Users need a way to hide obsolete records from default operational views
without changing their business meaning or history.

## Decision

Archival is represented by an optional `archived_at` timestamp that is
independent of lifecycle status. Archiving excludes a record from default
operational lists but preserves its lifecycle status, identity, and full
history. Direct lookup by permanent ID still returns archived records.

## Consequences

- Archived cattle that was `ON_FARM` remains `ON_FARM` but is hidden from
  default search.
- Lifecycle transitions and commercial history remain meaningful regardless of
  archival state.
- Unarchiving is a metadata change, not a lifecycle transition.

## Alternatives Considered

- **Treating archive as a lifecycle status** was rejected because it loses
  whether cattle was on-farm, sold, dead, or removed.
- **Physical deletion of inactive records** was rejected because it destroys
  audit evidence and transaction history.
