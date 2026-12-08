# Weighings And Performance

This document describes independent weight measurements, atomic batch and
grouped operations, performance calculations, and bounded reports for the
Bovis backend.

## Measurement Ownership

Weighings represent herd measurements only. Purchases and sales never create,
own, reverse, edit, or delete weighing records; their commercial weights live
exclusively in transaction item snapshots. The weighing use cases accept no
transaction dependencies, so a posted transaction cannot create or modify a
measurement.

## Valid Measurements

A weighing records one positive decimal weight in kilograms (quantized to two
decimal places), one cattle reference, a non-future date, optional English
description, actor, version, and timestamps.

- Zero or negative weights return `400`/`422` and create nothing.
- Future dates return `400` and create nothing.

## Effective-Date Rules

A weighing date is valid exactly when it falls inside an on-farm interval
derived from the cattle's complete status history (see
`docs/domain-model.md`). Current archival or lifecycle state does not prevent
a valid backdated entry: a weighing dated inside an earlier `ON_FARM` period
is accepted even when the cattle is now sold, dead, removed, or archived.
Dates before registration or after a terminating transition return `409`.

## Daily Uniqueness

At most one weighing exists for the same cattle and calendar date. A duplicate
returns `409` (`DUPLICATE_DAILY_WEIGHING`) and preserves the existing
measurement. Corrections that change the date revalidate lifecycle and
uniqueness rules.

## Correction and Deletion

`PATCH /api/v1/weighings/{weighingId}` corrects weight, date, and description
using the optimistic `version`. Stale versions return `409`
(`STALE_VERSION`) without overwriting newer state.

Physical deletion is allowed for corrections that must remove a measurement.
`DELETE /api/v1/weighings/{weighingId}` removes the record and writes a
`WEIGHING_DELETE` audit event containing the complete prior state.
Single-record deletion requires a body containing the current `version` and an
optional `reason`. Grouped deletion
(`DELETE /api/v1/weighings/groups?group_date=...`) removes every
measurement on one date and writes one audit event per removed record.

## Atomic Batch

`POST /api/v1/weighings/batch` validates every item before persisting any:
unknown cattle, invalid weights, future dates, lifecycle conflicts, duplicate
cattle within the batch, and existing daily measurements are all collected as
indexed errors. Any failure returns `400` (`BATCH_VALIDATION_FAILED`) with the
item indexes and persists nothing. A fully valid batch stages every weighing
and one audit event per item in a single commit.

The request requires `Idempotency-Key`. Identical successful retries return the
original measurement results without repeating writes or audits. Another payload
for the same completed actor/operation/key returns `409`; failed commands do not
retain successful replay records.

## Grouped Operations

`GET /api/v1/weighings/groups?page=1&size=20` returns complete daily counts and
average weights in kilograms, ordered newest first. Database aggregation includes
all measurements for each date before paging the date groups; neither the number
of measurements on a date nor the overall history can truncate an aggregate.
The response contains `items`, `total`, `page`, and `size`; `total` counts dates,
not measurements. Bounds follow [shared API conventions](api-conventions.md).
For example, one date containing weights of 300 kg and 400 kg produces:

```json
{"items":[{"date":"2026-01-20","count":2,"averageWeight":350.0}],"total":1,"page":1,"size":20}
```

`GET /api/v1/weighings/groups/{group_date}/weighings?page=1&size=20` returns
the individual measurements for one recorded date as a bounded page, ordered by
recorded date and ID descending. Each item includes the weighing version needed
for correction and deletion. Cattle and breed display metadata remain available
from the cattle and breed catalogs.

A group date change moves every
weighing recorded on one date to a new non-future date only when every member
remains lifecycle-valid and unique for the new date; otherwise the service
returns `409` and changes nothing in the group.

## GMD

Average daily gain (GMD) uses the latest two dated weighings:
`(latest weight - previous weight) / elapsed days` in kilograms per day,
quantized to two decimals with signed rounding (weight loss yields negative
GMD). With fewer than two weighings, GMD is `null` rather than zero.

## Matrix, Herd Summary, and Export

- `GET /api/v1/weighings/matrix?dates=...` builds the weight comparison
  matrix for distinct selected dates: sorted dates, sorted cattle rows, per-
  interval GMD between consecutive selected dates, average GMD, and total
  gain. Duplicate dates return `400`; at most 12 dates and 100 rows are
  allowed. Missing interval weights produce `null` GMD values.
- `GET /api/v1/weighings/herd-summary` returns one bounded, paginated row per
  measured cattle with latest weight and GMD (page size capped at 100).
- `POST /api/v1/weighings/matrix/export` renders the same matrix result model
  as an XLSX workbook with kilogram and kilogram-per-day column units, using
  only the standard library.

All report queries load bounded sets in single statements without per-cattle
query growth.

## Audit Evidence

Every material weighing command stages an English audit event
(`WEIGHING_CREATE`, `WEIGHING_BATCH_CREATE`, `WEIGHING_UPDATE`,
`WEIGHING_DELETE`, `WEIGHING_GROUP_DATE_CHANGE`, `WEIGHING_GROUP_DELETE`)
recording actor, request identifier, prior state, and new state. Rolled-back
commands leave no success audit event.

## Error Codes

| Code | HTTP | Meaning |
| --- | --- | --- |
| `WEIGHING_NOT_FOUND` | 404 | Referenced weighing does not exist. |
| `DUPLICATE_DAILY_WEIGHING` | 409 | A measurement already exists for the cattle and date. |
| `BATCH_VALIDATION_FAILED` | 400 | One or more batch items are invalid (indexed errors). |
| `LIFECYCLE_DATE_CONFLICT` | 409 | Date is outside an on-farm period or conflicts with later history. |
| `STALE_VERSION` | 409 | Optimistic version does not match current state. |
| `VALIDATION_ERROR` | 400 | Business validation failed, for example a future date or non-positive weight. |

Every documented rule above maps to a passing unit test in
`tests/unit/weighing/`.
