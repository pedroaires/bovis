# Backend API Usage

Every operation below is authenticated with
`Authorization: Bearer <access_token>` unless it is a login, refresh, logout, or
health probe. Request and response examples are validated against the generated
Pydantic/OpenAPI schemas by
`tests/unit/routers/test_api_usage_examples.py`; no HTTP request is sent.

Shared pagination, ordering, idempotency, version, and error rules are described
in [Shared API Conventions](api-conventions.md). The full contract is
[`openapi.json`](openapi.json). Dates are ISO `YYYY-MM-DD`, timestamps are ISO
8601, and weights use kilograms.

## Errors

All failures use one problem-detail body. Domain conflicts also include
structured `errors`, and validation failures include field locations.

<!-- validate: ProblemResponse -->
```json
{
  "type": "about:blank",
  "title": "Conflict",
  "status": 409,
  "code": "DUPLICATE_CATTLE_NUMBER_CONFIRMATION_REQUIRED",
  "detail": "operational duplicate cattle numbers require confirmation",
  "instance": "/api/v1/cattle",
  "requestId": "8f6b1f70-2f1f-4a5c-9a52-0f2ee35f3d0d",
  "errors": [
    {"cattle_number": "C001", "cattle_ids": [12, 34], "item_indexes": [0]}
  ]
}
```

## Authentication

<!-- operation: POST /api/v1/auth/login -->
Create a session. The response contains a short-lived access token, an opaque
rotating refresh token, and the public user record.

<!-- validate: LoginRequest -->
```json
{"email": "owner@example.com", "password": "correct horse battery"}
```

<!-- validate: LoginResponse -->
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiJ9.access",
  "refresh_token": "opaque-refresh-token",
  "user": {
    "id": 1, "email": "owner@example.com", "display_name": "Owner",
    "is_admin": true, "active": true, "version": 1
  }
}
```

<!-- operation: POST /api/v1/auth/refresh -->
Rotate the presented refresh token. Reuse of a rotated token returns `401` and
revokes the remaining family before responding.

<!-- validate: RefreshRequest -->
```json
{"refresh_token": "opaque-refresh-token"}
```

<!-- validate: TokenResponse -->
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiJ9.new-access",
  "refresh_token": "rotated-refresh-token",
  "user": {
    "id": 1, "email": "owner@example.com", "display_name": "Owner",
    "is_admin": true, "active": true, "version": 1
  }
}
```

<!-- operation: POST /api/v1/auth/logout -->
Revoke the refresh token. Already-issued access tokens remain valid until they
expire. The response is `204 No Content`.

<!-- validate: LogoutRequest -->
```json
{"refresh_token": "rotated-refresh-token"}
```

<!-- operation: GET /api/v1/auth/me -->
Return the authenticated account's public fields.

<!-- validate: UserResponse -->
```json
{
  "id": 1, "email": "owner@example.com", "display_name": "Owner",
  "is_admin": true, "active": true, "version": 1
}
```

## Users

Administrator-only account management. Passwords are accepted only as input and
stored as Argon2 hashes.

<!-- operation: GET /api/v1/users -->
Page accounts by permanent ID ascending.

<!-- validate: Page[UserResponse] -->
```json
{
  "items": [
    {
      "id": 1, "email": "owner@example.com", "display_name": "Owner",
      "is_admin": true, "active": true, "version": 1
    }
  ],
  "total": 1, "page": 1, "size": 20
}
```

<!-- operation: POST /api/v1/users -->
Create an active account.

<!-- validate: CreateUserRequest -->
```json
{
  "email": "vet@example.com", "display_name": "Farm Vet",
  "password": "another long password", "is_admin": false
}
```

<!-- validate: UserResponse -->
```json
{
  "id": 2, "email": "vet@example.com", "display_name": "Farm Vet",
  "is_admin": false, "active": true, "version": 1
}
```

<!-- operation: PATCH /api/v1/users/{user_id} -->
Activate, disable, or rename an account using its current version. A stale
version returns `409 STALE_VERSION`.

<!-- validate: UpdateUserRequest -->
```json
{"version": 1, "display_name": "Farm Veterinarian", "active": false}
```

## Breeds

<!-- operation: POST /api/v1/breeds -->
Create an explicit catalog entry; cattle never create breeds implicitly.

<!-- validate: BreedCreateRequest -->
```json
{"name": "nelore", "displayName": "Nelore"}
```

<!-- validate: BreedResponse -->
```json
{
  "id": 1, "name": "nelore", "displayName": "Nelore",
  "createdAt": "2026-01-01T09:00:00Z", "updatedAt": "2026-01-01T09:00:00Z",
  "version": 1
}
```

<!-- operation: GET /api/v1/breeds -->
Page the catalog by permanent ID ascending.

<!-- validate: Page[BreedResponse] -->
```json
{
  "items": [
    {
      "id": 1, "name": "nelore", "displayName": "Nelore",
      "createdAt": "2026-01-01T09:00:00Z", "updatedAt": "2026-01-01T09:00:00Z",
      "version": 1
    }
  ],
  "total": 1, "page": 1, "size": 20
}
```

<!-- operation: GET /api/v1/breeds/{breed_id} -->
Return one breed by permanent identifier.

<!-- validate: BreedResponse -->
```json
{
  "id": 1, "name": "nelore", "displayName": "Nelore",
  "createdAt": "2026-01-01T09:00:00Z", "updatedAt": "2026-01-01T09:00:00Z",
  "version": 1
}
```

<!-- operation: DELETE /api/v1/breeds/{breed_id} -->
Delete an unreferenced breed. A referenced breed returns `409 BREED_IN_USE`.
The response is `204 No Content`.

## Cattle

<!-- operation: POST /api/v1/cattle -->
Register cattle directly as `ON_FARM`. When the number would match another
unarchived `ON_FARM` record, omit confirmation first: the `409` response lists
every match and persists nothing. Resubmit with
`confirm_duplicate_numbers: true` after reviewing it.

<!-- validate: CattleRegisterRequest -->
```json
{
  "cattleNumber": "C001", "breedId": 1, "registrationDate": "2026-01-02",
  "birthDate": "2025-08-01", "notes": "Purchased at auction",
  "confirm_duplicate_numbers": false
}
```

<!-- validate: CattleResponse -->
```json
{
  "cattleId": 100, "cattleNumber": "C001", "breedId": 1,
  "origin": "DIRECT_REGISTRATION", "registrationDate": "2026-01-02",
  "birthDate": "2025-08-01", "status": "ON_FARM",
  "notes": "Purchased at auction", "archivedAt": null,
  "createdAt": "2026-01-02T10:00:00Z", "updatedAt": "2026-01-02T10:00:00Z",
  "version": 1
}
```

<!-- operation: GET /api/v1/cattle -->
Page cattle by permanent ID ascending. Number search may return several records
sharing one number. `status` and `origin` accept only their OpenAPI enum values.

<!-- validate: Page[CattleResponse] -->
```json
{
  "items": [
    {
      "cattleId": 100, "cattleNumber": "C001", "breedId": 1,
      "origin": "DIRECT_REGISTRATION", "registrationDate": "2026-01-02",
      "birthDate": "2025-08-01", "status": "ON_FARM",
      "notes": "Purchased at auction", "archivedAt": null,
      "createdAt": "2026-01-02T10:00:00Z", "updatedAt": "2026-01-02T10:00:00Z",
      "version": 1
    }
  ],
  "total": 1, "page": 1, "size": 20
}
```

<!-- operation: GET /api/v1/cattle/{cattle_id} -->
Return the exact record regardless of number reuse or archival state.

<!-- validate: CattleResponse -->
```json
{
  "cattleId": 100, "cattleNumber": "C001", "breedId": 1,
  "origin": "DIRECT_REGISTRATION", "registrationDate": "2026-01-02",
  "birthDate": "2025-08-01", "status": "ON_FARM",
  "notes": "Purchased at auction", "archivedAt": null,
  "createdAt": "2026-01-02T10:00:00Z", "updatedAt": "2026-01-02T10:00:00Z",
  "version": 1
}
```

<!-- operation: PATCH /api/v1/cattle/{cattle_id}/metadata -->
Correct only mutable metadata. Lifecycle status, origin, and archival state
cannot be changed here, and a stale version returns `409`.

<!-- validate: CattleMetadataUpdateRequest -->
```json
{"version": 1, "birthDate": "2025-08-02", "notes": "Corrected birth date"}
```

<!-- operation: POST /api/v1/cattle/{cattle_id}/death -->
Register death on a non-future date that falls inside an on-farm period.

<!-- validate: CattleDeathRequest -->
```json
{"effectiveDate": "2026-02-10", "reason": "Illness"}
```

<!-- validate: CattleResponse -->
```json
{
  "cattleId": 100, "cattleNumber": "C001", "breedId": 1,
  "origin": "DIRECT_REGISTRATION", "registrationDate": "2026-01-02",
  "birthDate": "2025-08-02", "status": "DEAD",
  "notes": "Corrected birth date", "archivedAt": null,
  "createdAt": "2026-01-02T10:00:00Z", "updatedAt": "2026-02-10T10:00:00Z",
  "version": 2
}
```

<!-- operation: POST /api/v1/cattle/{cattle_id}/archive -->
Set archival metadata without changing lifecycle status.

<!-- validate: CattleResponse -->
```json
{
  "cattleId": 100, "cattleNumber": "C001", "breedId": 1,
  "origin": "DIRECT_REGISTRATION", "registrationDate": "2026-01-02",
  "birthDate": "2025-08-02", "status": "DEAD",
  "notes": "Corrected birth date", "archivedAt": "2026-02-11T09:00:00Z",
  "createdAt": "2026-01-02T10:00:00Z", "updatedAt": "2026-02-11T09:00:00Z",
  "version": 3
}
```

<!-- operation: GET /api/v1/cattle/{cattle_id}/history -->
Page lifecycle events by effective date, creation time, then ID ascending.

<!-- validate: Page[CattleStatusEventResponse] -->
```json
{
  "items": [
    {
      "id": 1, "cattleId": 100, "previousStatus": null, "newStatus": "ON_FARM",
      "effectiveDate": "2026-01-02", "reason": "direct registration",
      "actorId": 1, "relatedTransactionId": null,
      "createdAt": "2026-01-02T10:00:00Z"
    }
  ],
  "total": 1, "page": 1, "size": 20
}
```

## Weighings

Weighings are herd measurements only. Commercial weights never create
measurements, and measurements never create transactions.

<!-- operation: POST /api/v1/weighings -->
Record one measurement for one cattle and date.

<!-- validate: WeighingCreateRequest -->
```json
{
  "cattleId": 100, "weight": 320.5, "recordedDate": "2026-01-10",
  "description": "Monthly weighing"
}
```

<!-- validate: WeighingResponse -->
```json
{
  "id": 900, "cattleId": 100, "weight": 320.5, "recordedDate": "2026-01-10",
  "description": "Monthly weighing", "actorId": 1,
  "createdAt": "2026-01-10T11:00:00Z", "updatedAt": "2026-01-10T11:00:00Z",
  "version": 1
}
```

<!-- operation: POST /api/v1/weighings/batch -->
Record an atomic batch. The required `Idempotency-Key` header is scoped to the
actor and operation. Any invalid item returns indexed errors and persists none.

<!-- validate: WeighingBatchCreateRequest -->
```json
{
  "items": [
    {"cattleId": 100, "weight": 320.5, "recordedDate": "2026-01-10"},
    {"cattleId": 101, "weight": 298.0, "recordedDate": "2026-01-10",
     "description": "Herd weighing"}
  ]
}
```

<!-- validate: list[WeighingResponse] -->
```json
[
  {
    "id": 900, "cattleId": 100, "weight": 320.5, "recordedDate": "2026-01-10",
    "description": null, "actorId": 1,
    "createdAt": "2026-01-10T11:00:00Z", "updatedAt": "2026-01-10T11:00:00Z",
    "version": 1
  }
]
```

<!-- operation: PATCH /api/v1/weighings/{weighing_id} -->
Correct weight, date, or description using the current version. Date changes
revalidate lifecycle and one-per-day rules.

<!-- validate: WeighingUpdateRequest -->
```json
{"version": 1, "weight": 322.0, "description": "Re-weighed"}
```

<!-- operation: DELETE /api/v1/weighings/{weighing_id} -->
Physically delete one measurement with audit evidence. The version is required
in the body, and the response is `204 No Content`.

<!-- validate: WeighingRecordDeleteRequest -->
```json
{"version": 1, "reason": "Duplicate entry"}
```

<!-- operation: GET /api/v1/weighings/groups -->
Page complete daily summaries newest first. Every aggregate includes all
measurements for its date, and `total` counts dates rather than measurements.

<!-- validate: Page[GroupedSummaryResponse] -->
```json
{
  "items": [
    {"date": "2026-01-10", "count": 2, "averageWeight": 309.25}
  ],
  "total": 1, "page": 1, "size": 20
}
```

<!-- operation: GET /api/v1/weighings/groups/{group_date}/weighings -->
Page the individual measurements belonging to one recorded date. Each item
contains the current version for supported edit/delete operations.

<!-- validate: Page[WeighingResponse] -->
```json
{
  "items": [
    {
      "id": 900, "cattleId": 100, "weight": 320.5, "recordedDate": "2026-01-10",
      "description": null, "actorId": 1,
      "createdAt": "2026-01-10T11:00:00Z", "updatedAt": "2026-01-10T11:00:00Z",
      "version": 1
    }
  ],
  "total": 1, "page": 1, "size": 20
}
```

<!-- operation: POST /api/v1/weighings/groups/date-change -->
Move every measurement recorded on `group_date` to a new non-future date.

<!-- validate: WeighingGroupDateChangeRequest -->
```json
{"newDate": "2026-01-11"}
```

<!-- validate: list[WeighingResponse] -->
```json
[
  {
    "id": 900, "cattleId": 100, "weight": 320.5, "recordedDate": "2026-01-11",
    "description": null, "actorId": 1,
    "createdAt": "2026-01-10T11:00:00Z", "updatedAt": "2026-01-11T09:00:00Z",
    "version": 2
  }
]
```

<!-- operation: DELETE /api/v1/weighings/groups -->
Delete every measurement on `group_date` with one audit event per record. The
response is `204 No Content`.

<!-- validate: WeighingDeleteRequest -->
```json
{"reason": "Entries recorded on the wrong date"}
```

<!-- operation: GET /api/v1/weighings/matrix -->
Compare selected dates, for example:
`/api/v1/weighings/matrix?dates=2026-01-10&dates=2026-01-20&cattleIds=100`.
Dates are distinct and sorted; rows are sorted by cattle.

<!-- validate: MatrixResponse -->
```json
{
  "dates": ["2026-01-10", "2026-01-20"],
  "rows": [
    {
      "cattleId": 100, "cattleNumber": "C001",
      "weights": [320.5, 335.0], "intervalGmds": [1.45],
      "averageGmd": 1.45, "totalGain": 14.5
    }
  ]
}
```

<!-- operation: POST /api/v1/weighings/matrix/export -->
Return the same matrix result as an XLSX workbook with media type
`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`.

<!-- validate: MatrixDatesRequest -->
```json
{"dates": ["2026-01-10", "2026-01-20"], "cattleIds": [100]}
```

<!-- operation: GET /api/v1/weighings/herd-summary -->
Page one latest-weight row per measured cattle.

<!-- validate: Page[HerdSummaryItemResponse] -->
```json
{
  "items": [
    {"cattleId": 100, "latestWeight": 335.0, "latestDate": "2026-01-20", "gmd": 1.45}
  ],
  "total": 1, "page": 1, "size": 20
}
```

<!-- operation: GET /api/v1/weighings/cattle/{cattle_id}/history -->
Page one cattle's measurements by date then ID, descending.

<!-- validate: Page[WeighingResponse] -->
```json
{
  "items": [
    {
      "id": 901, "cattleId": 100, "weight": 335.0, "recordedDate": "2026-01-20",
      "description": null, "actorId": 1,
      "createdAt": "2026-01-20T11:00:00Z", "updatedAt": "2026-01-20T11:00:00Z",
      "version": 1
    }
  ],
  "total": 1, "page": 1, "size": 20
}
```

<!-- operation: GET /api/v1/weighings/cattle/{cattle_id}/latest -->
Return the latest measurement, or `null` when the cattle has none.

<!-- validate: WeighingResponse -->
```json
{
  "id": 901, "cattleId": 100, "weight": 335.0, "recordedDate": "2026-01-20",
  "description": null, "actorId": 1,
  "createdAt": "2026-01-20T11:00:00Z", "updatedAt": "2026-01-20T11:00:00Z",
  "version": 1
}
```

<!-- operation: GET /api/v1/weighings/cattle/{cattle_id}/performance -->
Return measurement count, latest weight, previous weight, and GMD in kg/day.
GMD is `null` with fewer than two measurements.

<!-- validate: PerformanceResponse -->
```json
{
  "cattleId": 100, "measurementCount": 2, "latestWeight": 335.0,
  "latestDate": "2026-01-20", "previousWeight": 320.5, "gmd": 1.45
}
```

## Medications

<!-- operation: POST /api/v1/medications -->
Create a catalog entry. Treatments refuse unknown medication identifiers.

<!-- validate: MedicationCreateRequest -->
```json
{"name": "ivermectin", "displayName": "Ivermectin", "notes": "Injectable"}
```

<!-- validate: MedicationResponse -->
```json
{
  "id": 5, "name": "ivermectin", "displayName": "Ivermectin", "active": true,
  "notes": "Injectable", "createdAt": "2026-01-05T08:00:00Z",
  "updatedAt": "2026-01-05T08:00:00Z", "version": 1
}
```

<!-- operation: GET /api/v1/medications -->
Page the catalog by permanent ID ascending.

<!-- validate: Page[MedicationResponse] -->
```json
{
  "items": [
    {
      "id": 5, "name": "ivermectin", "displayName": "Ivermectin", "active": true,
      "notes": "Injectable", "createdAt": "2026-01-05T08:00:00Z",
      "updatedAt": "2026-01-05T08:00:00Z", "version": 1
    }
  ],
  "total": 1, "page": 1, "size": 20
}
```

<!-- operation: GET /api/v1/medications/{medication_id} -->
Return one medication by permanent identifier.

<!-- validate: MedicationResponse -->
```json
{
  "id": 5, "name": "ivermectin", "displayName": "Ivermectin", "active": true,
  "notes": "Injectable", "createdAt": "2026-01-05T08:00:00Z",
  "updatedAt": "2026-01-05T08:00:00Z", "version": 1
}
```

<!-- operation: PATCH /api/v1/medications/{medication_id} -->
Update metadata, notes, or the active flag using the current version.

<!-- validate: MedicationUpdateRequest -->
```json
{"version": 1, "active": false, "notes": "Discontinued"}
```

## Treatments

Treatments are independent from weighings, require at least one item, and accept
a non-future administration date inside an on-farm period.

<!-- operation: POST /api/v1/treatments -->
Record a treatment and all items atomically.

<!-- validate: TreatmentCreateRequest -->
```json
{
  "cattleId": 100, "administrationDate": "2026-01-12",
  "description": "Quarterly parasite control", "veterinarian": "Dr. Silva",
  "withdrawalDate": "2026-01-26",
  "items": [
    {"medicationId": 5, "dosage": 12.5, "unit": "mL", "route": "subcutaneous",
     "notes": "Left flank"}
  ]
}
```

<!-- validate: TreatmentResponse -->
```json
{
  "id": 700, "cattleId": 100, "administrationDate": "2026-01-12",
  "description": "Quarterly parasite control", "veterinarian": "Dr. Silva",
  "withdrawalDate": "2026-01-26", "actorId": 1,
  "createdAt": "2026-01-12T09:00:00Z", "updatedAt": "2026-01-12T09:00:00Z",
  "version": 1,
  "items": [
    {
      "id": 800, "treatmentId": 700, "medicationId": 5, "dosage": 12.5,
      "unit": "mL", "route": "subcutaneous", "notes": "Left flank",
      "createdAt": "2026-01-12T09:00:00Z", "updatedAt": "2026-01-12T09:00:00Z"
    }
  ]
}
```

<!-- operation: PATCH /api/v1/treatments/{treatment_id} -->
Correct a treatment with its current version. Sending `items` replaces the
complete item set.

<!-- validate: TreatmentUpdateRequest -->
```json
{
  "version": 1, "description": "Adjusted parasite control",
  "items": [{"medicationId": 5, "dosage": 10.0, "unit": "mL"}]
}
```

<!-- operation: DELETE /api/v1/treatments/{treatment_id} -->
Physically delete a treatment and its items with a required reason and audit
evidence. The response is `204 No Content`.

<!-- validate: TreatmentDeleteRequest -->
```json
{"reason": "Recorded for the wrong cattle"}
```

<!-- operation: GET /api/v1/treatments/cattle/{cattle_id}/history -->
Page treatments newest first.

<!-- validate: Page[TreatmentResponse] -->
```json
{
  "items": [
    {
      "id": 700, "cattleId": 100, "administrationDate": "2026-01-12",
      "description": "Quarterly parasite control", "veterinarian": "Dr. Silva",
      "withdrawalDate": "2026-01-26", "actorId": 1,
      "createdAt": "2026-01-12T09:00:00Z", "updatedAt": "2026-01-12T09:00:00Z",
      "version": 1,
      "items": [
        {
          "id": 800, "treatmentId": 700, "medicationId": 5, "dosage": 12.5,
          "unit": "mL", "route": "subcutaneous", "notes": "Left flank",
          "createdAt": "2026-01-12T09:00:00Z", "updatedAt": "2026-01-12T09:00:00Z"
        }
      ]
    }
  ],
  "total": 1, "page": 1, "size": 20
}
```

## Transactions

Purchases and sales are posted atomically. The server calculates item values,
subtotal, and total; clients must not send calculated fields. Both commands
require `Idempotency-Key`, and duplicate operational numbers require the explicit
snake_case `confirm_duplicate_numbers` acknowledgement.

<!-- operation: POST /api/v1/transactions/purchases -->
Buy cattle. Every item references an existing breed and creates a distinct
`ON_FARM` cattle with origin `PURCHASE`.

<!-- validate: PurchaseRequest -->
```json
{
  "transactionDate": "2026-02-01", "pricingModel": "BY_WEIGHT",
  "counterparty": "Auction House", "description": "February intake",
  "adjustment": 25.0, "confirm_duplicate_numbers": false,
  "items": [
    {"cattleNumber": "P100", "breedId": 1, "commercialWeight": 310.0,
     "unitPrice": 12.5, "birthDate": "2025-06-01"}
  ]
}
```

<!-- validate: TransactionResponse -->
```json
{
  "id": 300, "operation": "PURCHASE", "pricingModel": "BY_WEIGHT",
  "state": "POSTED", "transactionDate": "2026-02-01",
  "counterparty": "Auction House", "description": "February intake",
  "subtotal": 3875.0, "adjustment": 25.0, "total": 3900.0, "actorId": 1,
  "createdAt": "2026-02-01T10:00:00Z", "updatedAt": "2026-02-01T10:00:00Z",
  "version": 1, "reversalOfId": null, "reversalId": null,
  "reversalReason": null,
  "items": [
    {"cattleId": 120, "cattleNumber": "P100", "breedName": "Nelore",
     "commercialWeight": 310.0, "unitPrice": 12.5, "itemValue": 3875.0}
  ]
}
```

<!-- operation: POST /api/v1/transactions/sales -->
Sell distinct unarchived `ON_FARM` cattle. `BY_HEAD` omits weight.

<!-- validate: SaleRequest -->
```json
{
  "transactionDate": "2026-03-01", "pricingModel": "BY_HEAD",
  "counterparty": "Local Buyer", "items": [
    {"cattleId": 100, "unitPrice": 4200.0}
  ]
}
```

<!-- validate: TransactionResponse -->
```json
{
  "id": 301, "operation": "SALE", "pricingModel": "BY_HEAD",
  "state": "POSTED", "transactionDate": "2026-03-01",
  "counterparty": "Local Buyer", "description": null,
  "subtotal": 4200.0, "adjustment": 0.0, "total": 4200.0, "actorId": 1,
  "createdAt": "2026-03-01T10:00:00Z", "updatedAt": "2026-03-01T10:00:00Z",
  "version": 1, "reversalOfId": null, "reversalId": null,
  "reversalReason": null,
  "items": [
    {"cattleId": 100, "cattleNumber": "C001", "breedName": "Nelore",
     "commercialWeight": null, "unitPrice": 4200.0, "itemValue": 4200.0}
  ]
}
```

<!-- operation: GET /api/v1/transactions -->
Page summaries newest first with optional `operation` and `state` filters.

<!-- validate: TransactionPage -->
```json
{
  "items": [
    {
      "id": 301, "operation": "SALE", "pricingModel": "BY_HEAD",
      "state": "POSTED", "transactionDate": "2026-03-01",
      "counterparty": "Local Buyer", "description": null,
      "subtotal": 4200.0, "adjustment": 0.0, "total": 4200.0, "actorId": 1,
      "createdAt": "2026-03-01T10:00:00Z", "updatedAt": "2026-03-01T10:00:00Z",
      "version": 1, "reversalOfId": null, "reversalId": null,
      "reversalReason": null
    }
  ],
  "total": 1, "page": 1, "size": 20
}
```

<!-- operation: GET /api/v1/transactions/{transaction_id} -->
Return immutable snapshots, reversal links, and monetary values.

<!-- validate: TransactionResponse -->
```json
{
  "id": 301, "operation": "SALE", "pricingModel": "BY_HEAD",
  "state": "POSTED", "transactionDate": "2026-03-01",
  "counterparty": "Local Buyer", "description": null,
  "subtotal": 4200.0, "adjustment": 0.0, "total": 4200.0, "actorId": 1,
  "createdAt": "2026-03-01T10:00:00Z", "updatedAt": "2026-03-01T10:00:00Z",
  "version": 1, "reversalOfId": null, "reversalId": null,
  "reversalReason": null,
  "items": [
    {"cattleId": 100, "cattleNumber": "C001", "breedName": "Nelore",
     "commercialWeight": null, "unitPrice": 4200.0, "itemValue": 4200.0}
  ]
}
```

<!-- operation: PATCH /api/v1/transactions/{transaction_id}/metadata -->
Correct only `counterparty` and `description`. Any structural field returns
`409`.

<!-- validate: TransactionMetadataRequest -->
```json
{"version": 1, "counterparty": "Neighbor Farm", "description": "Corrected buyer"}
```

<!-- operation: POST /api/v1/transactions/{transaction_id}/reversals -->
Append one linked compensating reversal. Later history blocks the reversal;
restoring duplicate operational numbers requires explicit confirmation.

<!-- validate: ReversalRequest -->
```json
{"reason": "Buyer withdrew", "confirm_duplicate_numbers": false}
```

<!-- validate: TransactionResponse -->
```json
{
  "id": 302, "operation": "SALE", "pricingModel": "BY_HEAD",
  "state": "REVERSED", "transactionDate": "2026-03-01",
  "counterparty": "Local Buyer", "description": null,
  "subtotal": 4200.0, "adjustment": 0.0, "total": 4200.0, "actorId": 1,
  "createdAt": "2026-03-01T10:00:00Z", "updatedAt": "2026-03-02T10:00:00Z",
  "version": 2, "reversalOfId": null, "reversalId": 302,
  "reversalReason": "Buyer withdrew",
  "items": [
    {"cattleId": 100, "cattleNumber": "C001", "breedName": "Nelore",
     "commercialWeight": null, "unitPrice": 4200.0, "itemValue": 4200.0}
  ]
}
```

## Health

<!-- operation: GET /health/live -->
Report process liveness without authentication.

<!-- validate: HealthStatus -->
```json
{"status": "ok"}
```

<!-- operation: GET /health/ready -->
Report database readiness without authentication. When PostgreSQL is
unavailable, readiness returns `503` while liveness stays healthy.

<!-- validate: HealthStatus -->
```json
{"status": "ok"}
```
