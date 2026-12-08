# ADR 006: Transaction Weight Separate from Weighing Records

## Status

Accepted

## Context

Commercial transactions need an immutable snapshot of weight at posting time,
while herd measurements need independent correction and deletion rules.

## Decision

Transaction items own an immutable commercial weight snapshot that is stored
with the item. Purchases and sales never create, own, reverse, edit, or delete
weighing records. Weighings remain independent herd measurements with their own
validity, uniqueness, and audit rules.

## Consequences

- Transaction totals are stable even if later weighings change.
- Weighing reports contain only herd measurements.
- Correction and reversal rules are simpler because the two concepts do not
  interact.

## Alternatives Considered

- **Linking transaction items to weighing records** was rejected because a
  later weighing correction would create uncertainty about the transaction's
  historical value.
- **Creating weighings from transactions** was rejected because it conflates
  commercial snapshots with herd measurement history.
