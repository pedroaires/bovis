# Breed and Cattle Registry

This document describes the breed catalog, permanent cattle identity,
reusable operational numbers, lifecycle history, archival, and date rules for
the Bovis backend.

## Overview

The registry stores one retained record per animal. Each record has a
server-generated permanent identifier (`cattleId`) that never changes, while
its farm-facing cattle number (`cattleNumber`) is an operational label that can
be reused, including explicitly confirmed operational duplicates.
Lifecycle status changes only through named operations, and every change
appends an immutable status event.

All endpoints, fields, error codes, and backend-generated messages are in
English. API fields use camelCase (`cattleId`, `cattleNumber`,
`registrationDate`); Python and database identifiers use snake_case
(`cattle_id`, `cattle_number`).

## Breeds

Breeds are an explicit catalog. Cattle creation references an existing breed by
`breedId` and never creates a breed from free text, so misspellings cannot
silently fragment reference data.

- `POST /api/v1/breeds` creates a breed from a unique name and a display name.
  Names are normalized (lowercased, whitespace-collapsed) for uniqueness.
- `GET /api/v1/breeds` lists every breed.
- `GET /api/v1/breeds/{breedId}` returns one breed.
- `DELETE /api/v1/breeds/{breedId}` deletes an unreferenced breed. When any
  cattle references the breed, the service returns `409` and preserves it.

Unknown `breedId` references on cattle registration return `404` and create
nothing.

## Cattle Identity and Number Reuse

The permanent `cattleId` identifies the animal for every command, relationship,
and history lookup. Number search can return multiple operational and historical records:

- `GET /api/v1/cattle?cattleNumber=C001` returns every retained record that
  carries that number, each with its own `cattleId`, `status`, and archival
  state.
- Reuse needs no confirmation when all matches are non-operational (sold,
  dead, removed, or archived). Registration, purchase, or sale reversal that
  produces operational duplicates returns
  `409 DUPLICATE_CATTLE_NUMBER_CONFIRMATION_REQUIRED` unless
  `confirm_duplicate_numbers=true` is explicitly supplied. This field keeps
  its snake_case spelling in the API.
- The warning lists `cattle_number`, all matching `cattle_ids`, and affected
  zero-based `item_indexes` in `errors` and writes nothing. Review those
  matches before confirming. Successful confirmation is recorded in audit
  evidence under `duplicate_number_confirmation`; it never bypasses other rules.
- Archived cattle remain reachable by `cattleId` and are excluded only from
  default operational lists.

There is no physical cattle deletion. Records and their history are retained
forever, including `REMOVED` and archived records.

## Registration and Metadata

`POST /api/v1/cattle` registers cattle directly with origin
`DIRECT_REGISTRATION`, an existing breed, an unused or explicitly confirmed number, and
a non-future registration date. The command atomically creates the record and
its initial `ON_FARM` status event.

`PATCH /api/v1/cattle/{cattleId}/metadata` corrects mutable fields (`notes`,
`birthDate`) using the current `version`. Stale versions return `409` without
overwriting newer state. Lifecycle status, origin, and archival state cannot be
changed through this endpoint.

## Lifecycle and Date Rules

Lifecycle status is one of `ON_FARM`, `SOLD`, `DEAD`, or `REMOVED`. Status
changes only through direct registration, purchase, sale, death, or reversal
operations. Every transition appends a status event with the previous status
when applicable, new status, effective date, reason, actor, timestamp, and a
related transaction when applicable.

Shared effective-date rules:

1. Every business date is a calendar date and cannot be in the future. Future
   dates return `400` and write nothing.
2. Registration and purchase establish the first `ON_FARM` event.
3. A death date must fall inside an `ON_FARM` interval and must not conflict
   with later status history. Conflicting transitions return `409`.
4. Weighing and treatment dates (later capabilities) are valid exactly when
   they fall inside an `ON_FARM` interval, evaluated against the complete
   timeline rather than only current status.

`POST /api/v1/cattle/{cattleId}/death` marks on-farm cattle `DEAD` with a
required reason and appends the transition event.

## Archival

`POST /api/v1/cattle/{cattleId}/archive` sets `archivedAt` independently of
lifecycle status. Archival never changes status, identity, or history; it only
excludes the record from default operational lists.

## History

`GET /api/v1/cattle/{cattleId}/history` returns every status event in
deterministic effective-date and creation order.

## Audit Evidence

Every material command stages an English audit event (`BREED_CREATE`,
`BREED_DELETE`, `CATTLE_REGISTER`, `CATTLE_UPDATE`, `CATTLE_DEATH`,
`CATTLE_ARCHIVE`) recording actor, request identifier, prior state, and new
state. Rolled-back commands leave no success audit event.

## Error Codes

| Code | HTTP | Meaning |
| --- | --- | --- |
| `BREED_NOT_FOUND` | 404 | Referenced breed does not exist. |
| `BREED_IN_USE` | 409 | Breed is referenced by cattle. |
| `CATTLE_NOT_FOUND` | 404 | Referenced cattle record does not exist. |
| `CATTLE_NUMBER_CONFLICT` | 409 | Operational number already reserved. |
| `STALE_VERSION` | 409 | Optimistic version does not match current state. |
| `INVALID_LIFECYCLE_TRANSITION` | 409 | Operation not allowed for current state. |
| `VALIDATION_ERROR` | 400 | Business validation failed, for example a future date. |

Request-shape failures (unknown fields, malformed values) return `422` through
standard request parsing before domain code runs.

Every documented transition above maps to a passing unit test in
`tests/unit/cattle/`.
