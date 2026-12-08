# Medication And Treatment

This document describes the explicit medication catalog, structured treatment
records, effective-date validation, correction, physical deletion, and audit
evidence for the Bovis backend.

## Medication Ownership

Medications are an explicit catalog: every medication has a display name, a
unique normalized name (lowercased, trimmed, internal whitespace collapsed),
an active flag, and optional notes. Treatments reference existing medications
by permanent identifier and never create them implicitly. Referencing an
unknown medication returns `404` (`MEDICATION_NOT_FOUND`) and creates no
medication. Duplicate normalized names return `409`
(`MEDICATION_NAME_CONFLICT`).

All medication and treatment endpoints, including catalog reads and history,
require an authenticated active user. The actor and request identifier come
from authentication and request middleware, never from treatment payloads.

## Treatment Structure

A treatment records one cattle, a non-future administration date, a required
description, an optional veterinarian, an optional withdrawal date, actor,
timestamps, optimistic version, and **at least one medication item**. Each
item references an existing medication and carries a positive dosage
(rounded half-up to three decimal places), a required unit, and optional route and
notes.

- Submitting a treatment without items (omitted or an empty list) returns
  `400` and creates nothing.
- Zero, negative, or missing dosages reject the complete treatment request
  without partial persistence.
- Dosages must be finite and remain between `0.001` and `9999999.999`
  after rounding, matching the database precision. Responses serialize decimal
  dosages as strings to preserve precision.
- Treatments have no relationship to weighings: creating, changing, or
  deleting a treatment never creates, updates, associates with, or deletes a
  weighing record.

## Effective-Date Rules

An administration date is valid exactly when it is not in the future and
falls inside an on-farm interval derived from the cattle's complete status
history (see `docs/domain-model.md`). Current archival or lifecycle state
does not prevent a valid backdated entry: a treatment dated inside an earlier
`ON_FARM` period is accepted even when the cattle is now sold, dead, removed,
or archived. Dates before registration or after a terminating transition
return `409` (`LIFECYCLE_DATE_CONFLICT`); future dates return `400`.

## Correction

`PATCH /api/v1/treatments/{treatmentId}` corrects description, veterinarian,
withdrawal date, administration date, and the full item list using the
optimistic `version`. Changing the administration date revalidates the
non-future and lifecycle rules. Replacing items validates every new item and
its medication references before applying; unknown medications return `404`
and leave the treatment unchanged.

Stale versions return `409` (`STALE_VERSION`) without changing the treatment.
Successful corrections advance the version atomically and record a
`TREATMENT_UPDATE` audit event containing the complete prior state (including
the previous items) and new state. The update timestamp advances while the
original actor and creation timestamp remain unchanged. Empty replacement
item lists are rejected without changing any field.

## Physical Deletion

`DELETE /api/v1/treatments/{treatmentId}` removes the treatment and its items
in one unit of work and records durable audit evidence. The request requires
a non-empty `reason`; missing reasons fail request validation (`422`) and
blank reasons fail business validation (`400`). Both delete nothing.
The audit event retains the complete prior state (including every
item), the actor, the timestamp, and the supplied reason.

## History

`GET /api/v1/treatments/cattle/{cattleId}/history` returns retained
treatments with their structured medication items in deterministic reverse-
chronological order (administration date descending, then identifier descending).
Unknown cattle return `404`.

Use `?page=1&size=20`; the response contains `items`, `total`, `page`, and
`size`. `BOVIS_DEFAULT_PAGE_SIZE` supplies the default and
`BOVIS_MAX_PAGE_SIZE` caps requested sizes. Page and size must be positive.
The database query applies offset and limit before loading items, with a
separate count query. No retained records are silently discarded after 200
entries: later pages remain accessible.

## Audit Evidence

Every material medication and treatment command stages an English audit event
(`MEDICATION_CREATE`, `MEDICATION_UPDATE`, `TREATMENT_CREATE`,
`TREATMENT_UPDATE`, `TREATMENT_DELETE`) recording actor, request identifier,
prior state, and new state. Medication corrections also retain their prior
metadata. Audit decimal dosages are stored as exact JSON strings.
Rolled-back commands leave no success audit event.

Treatment commands share one business/audit session, committed before the
response is delivered. Handler failures and commit failures roll back, and
sessions close on both success and failure. The treatment ORM mapping checks
the original version when flushing an update; a lost optimistic update maps
to `409` rather than overwriting another change.

## Request Examples

Create the catalog entry first with `POST /api/v1/medications`:

```json
{
  "name": "  Ivermectin  ",
  "displayName": "Ivermectin",
  "notes": "Injectable solution"
}
```

Using its returned ID (here `5`) and an existing cattle ID (here `100`),
submit `POST /api/v1/treatments`:

```json
{
  "cattleId": 100,
  "administrationDate": "2026-01-12",
  "description": "Quarterly parasite control",
  "veterinarian": "Dr. Smith",
  "withdrawalDate": "2026-01-20",
  "items": [
    {
      "medicationId": 5,
      "dosage": "1.250",
      "unit": "mL",
      "route": "subcutaneous"
    }
  ]
}
```

Correct an existing version-1 treatment with
`PATCH /api/v1/treatments/{treatment_id}`:

```json
{
  "version": 1,
  "description": "Corrected dosage",
  "items": [
    {
      "medicationId": 5,
      "dosage": "2.000",
      "unit": "mL",
      "route": "subcutaneous"
    }
  ]
}
```

Physically delete it with `DELETE /api/v1/treatments/{treatment_id}`:

```json
{
  "reason": "Entered against the wrong animal"
}
```

## Error Codes

| Code | HTTP | Meaning |
| --- | --- | --- |
| `MEDICATION_NOT_FOUND` | 404 | Referenced medication does not exist. |
| `MEDICATION_NAME_CONFLICT` | 409 | A medication with the normalized name already exists. |
| `TREATMENT_NOT_FOUND` | 404 | Referenced treatment does not exist. |
| `LIFECYCLE_DATE_CONFLICT` | 409 | Administration date is outside an on-farm period. |
| `STALE_VERSION` | 409 | Optimistic version does not match current state. |
| `VALIDATION_ERROR` | 400 | Business validation failed, for example a future date, empty items, or non-positive dosage. |

Every documented rule above maps to a passing unit test in
`tests/unit/treatment/`, plus schema inspection in
`tests/unit/routers/test_treatment_openapi.py` and mocked repository tests in
`tests/unit/database/test_treatment_repositories.py`. The request examples
are validated against Pydantic schemas without sending HTTP requests.

These tests prove validation, orchestration, staging, rollback intent, ORM
mapping, and generated query structure only. PostgreSQL transaction behavior,
real concurrent updates, database constraints, and HTTP integration remain
explicitly deferred; passing unit tests are not production verification.
