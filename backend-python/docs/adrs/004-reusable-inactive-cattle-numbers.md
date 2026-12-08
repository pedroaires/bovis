# ADR 004: Reusable Cattle Numbers With Confirmed Duplicates

## Status

Accepted

## Context

Farms reuse ear-tag or visual numbers over time. A global uniqueness constraint
would force artificial numbers and complicate daily operations.

## Decision

A cattle number is a reusable label, never identity. Non-operational matches
(sold, dead, removed, or archived) need no confirmation. Registration, purchase,
and sale reversal that produce operational duplicates require explicit
`confirm_duplicate_numbers=true`; otherwise they return a `409` warning with
all matching IDs and no writes. Confirmation and duplicate details are audited.
PostgreSQL provides a non-unique lookup index, not a uniqueness constraint.

## Consequences

- Farms can reuse numbers naturally.
- Search by number returns collections with lifecycle and archival context.
- Commands and relationships always use the permanent cattle ID to avoid
  ambiguity.

## Alternatives Considered

- **Global number uniqueness** was rejected because it forces the farm to
  maintain ever-growing unique labels.
- **Operational uniqueness** was rejected because occasional number sharing is
  legitimate. Silent duplicates were rejected in favor of explicit confirmation.
- **Soft-deleting cattle to free a number** was rejected because it destroys
  identity and history.
