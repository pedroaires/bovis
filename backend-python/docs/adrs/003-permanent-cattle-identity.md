# ADR 003: Permanent Cattle Identity

## Status

Accepted

## Context

Cattle must be traceable across operational number changes, sales, reversals,
and archival. We need a stable identity that survives reuse of farm-facing
labels.

## Decision

Each cattle record receives a generated bigint permanent identifier (`cattle_id`).
This identifier is used for all commands, relationships, status history, audit
events, and transaction snapshots. The operational `cattle_number` is a
human-facing label, not identity.

## Consequences

- Number reuse does not break historical references.
- Every lifecycle event, weighing, treatment, and transaction item can be
  traced to the correct record.
- APIs expose `cattleId` for identity and `cattleNumber` for display/search.

## Alternatives Considered

- **Using the cattle number as primary identity** was rejected because it
  prevents safe reuse and breaks historical records when a number is reassigned.
