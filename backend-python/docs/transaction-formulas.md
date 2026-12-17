# Transaction Formulas

This document defines the calculations and business rules for `PURCHASE` and
`SALE` transactions. All monetary values use the same currency unit, avoid
floating-point arithmetic, and are calculated by the backend; clients do not
author `item_value`, `subtotal`, or `total`.

## API operations

All routes require authentication and derive actor identity from the access token.
JSON uses camelCase for commercial fields, except the explicit
`confirm_duplicate_numbers` flag, which retains its snake_case spelling.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/v1/transactions/purchases` | Create cattle and post a purchase atomically. |
| POST | `/api/v1/transactions/sales` | Sell distinct, unarchived, currently on-farm cattle by permanent ID. |
| GET | `/api/v1/transactions` | Paginated summaries; `page`, `size`, `operation`, and `state` filters. |
| GET | `/api/v1/transactions/{transaction_id}` | Retained detail, snapshots, and reversal links. |
| PATCH | `/api/v1/transactions/{transaction_id}/metadata` | Versioned counterparty/description correction only. |
| POST | `/api/v1/transactions/{transaction_id}/reversals` | Append one compensating record with a required reason. |

There are no draft, cancellation, item-edit, or physical transaction-deletion
routes. Lists are ordered by transaction date then permanent ID, descending;
page size is capped by `BOVIS_MAX_PAGE_SIZE`. Details load one transaction's
items, not cattle activity histories. Posting accepts at most 1,000 items.

For example, a head-priced purchase request is:

```json
{
  "transactionDate": "2026-12-01",
  "pricingModel": "BY_HEAD",
  "counterparty": "Source farm",
  "items": [
    {"cattleNumber": "A1", "breedId": 1, "unitPrice": "100.00"}
  ]
}
```

This requires existing breed ID `1`; no breed or weighing is created implicitly.
The resulting cattle has a new permanent ID, origin `PURCHASE`, initial
`ON_FARM` status event, and an item value/total of `100.00`.

## Inputs

| Field | Type | Description |
| --- | --- | --- |
| `pricing_model` | enum | `BY_WEIGHT` or `BY_HEAD`. |
| `items` | array | One per cattle record in the transaction. |
| `item.unit_price` | decimal | Positive price per kilogram for `BY_WEIGHT`, or positive price per head for `BY_HEAD`. |
| `item.commercial_weight` | optional decimal | Required positive weight in kilograms for `BY_WEIGHT`; optional and informational for `BY_HEAD`. |
| `adjustment` | optional decimal | Signed value applied once to the transaction subtotal. Defaults to zero. May be positive or negative, but the resulting total must remain non-negative. |

## Calculations

### Item value

```text
BY_WEIGHT:
  item_value = round_half_up(commercial_weight * unit_price, 2)

BY_HEAD:
  item_value = round_half_up(unit_price, 2)
```

For `BY_WEIGHT`, `commercial_weight` is required and must be greater than zero.
For `BY_HEAD`, `commercial_weight` may be omitted or supplied for reference;
it is never used in the calculation.

### Subtotal

```text
subtotal = round_half_up(sum(item_value for each item), 2)
```

### Total

```text
total = round_half_up(subtotal + adjustment, 2)
```

`total` must be greater than or equal to zero. A negative total caused by an
adjustment larger than the subtotal is rejected as a validation error.

### Rounding

All rounding uses `ROUND_HALF_UP` to two decimal places. Intermediate products
are rounded per item so the subtotal is the exact sum of rounded item values.

## Immutable Snapshots

Every posted item stores the following immutable values:

- `permanent_cattle_id`: the cattle's permanent identity at posting time.
- `cattle_number`: the cattle's operational number at posting time.
- `breed_name`: the breed's display name at posting time.
- `commercial_weight`: the weight supplied for `BY_WEIGHT`, or the optional
  informational weight for `BY_HEAD`.
- `unit_price`: the price supplied for the item.
- `item_value`: the server-calculated value.

After posting, changes to cattle number, breed name, or cattle status do not
affect the stored snapshot. Metadata correction on a transaction can change only
counterparty and description. Item fields remain read-only.

The API exposes `permanent_cattle_id` as `cattleId`; the domain and database
field is `cattle_id`. Snapshot values never refer to weighing IDs.

Metadata correction requires the current `version`; stale versions return
`409 STALE_VERSION`. For example:

```json
{"version": 1, "counterparty": "Corrected farm"}
```

This increments the version and preserves an omitted description. Explicit
`"description": null` clears it. The audit event retains prior and new state.
Submitting structure such as operation, date, items, totals, or state returns
`409 TRANSACTION_CONFLICT`; reversed originals and compensating records cannot
receive metadata correction.

## Idempotency and lock intent

Purchase, sale, and reversal require an `Idempotency-Key` header, scoped to actor
and operation. A canonical payload hash includes duplicate-number confirmation.
Successful commands store their original `201` status and body for
`BOVIS_IDEMPOTENCY_TTL_SECONDS` (default 86,400 seconds). Matching retries
return the original result without duplicate cattle, status, or audit writes;
different payloads under a completed key return `409 TRANSACTION_CONFLICT`.
Expired keys can be claimed again and are not permanent duplicate protection.

The PostgreSQL adapter claims the unique actor/operation/key record and completes
it in the same business transaction. Sale and reversal lock affected cattle in
sorted permanent-ID order; reversal also locks the original transaction.
Metadata correction checks versions under the original transaction row lock.
Repositories stage writes only; the unit of work commits once or rolls back
business, audit, and idempotency records together.

Unit tests verify requested lock order, compiled SQL, and rollback intent.
Actual PostgreSQL locking, concurrency, and repository integration remain
deferred verification—not guarantees established by these tests.

## Duplicate-number warning and confirmation

Numbers are labels, not identity. Direct registration, purchase, and sale reversal
that would produce duplicate unarchived `ON_FARM` numbers require explicit
`confirm_duplicate_numbers=true`; its default is false. Purchase detects both
existing operational matches and repeated numbers within its own items.
Historical non-operational matches alone do not require confirmation.

Without confirmation, the command returns
`409 DUPLICATE_CATTLE_NUMBER_CONFIRMATION_REQUIRED`. Its problem-detail `errors`
list identifies the number, all matching permanent IDs, and zero-based item
indexes, for example:

```json
[
  {"cattle_number": "A1", "cattle_ids": [101, 103], "item_indexes": [0]}
]
```

Review the matches, then resubmit the request with
`"confirm_duplicate_numbers": true`. The warning persists no business or audit
changes and rolls back its idempotency claim, so the confirmed request may use
the same key. Successful confirmation is audited under
`duplicate_number_confirmation`, including `confirmed` and `duplicates`.
Identical confirmed retries replay the successful response, without new warnings
or audit events.

Confirmation permits shared labels only: every animal keeps a distinct
permanent ID, duplicate cattle IDs in a sale remain invalid, and confirmation
never overrides breed, price, date, lifecycle, or reversal-history validation.

## Reversal Blockers

A posted transaction can be reversed at most once. Reversal is blocked when any
item has later history in any of these categories:

- A lifecycle status event after the original transaction date.
- Another transaction involving the same cattle after the original transaction
  date.
- A weighing record dated after the original transaction date.
- A treatment record dated after the original transaction date.

The original transaction's own events are not blockers. The reversal request
returns a `409` conflict listing each blocking record by category and permanent
identifier. When blocked, no reversal, status change, or audit event is created.

## Effects of Reversal

- A new reversal transaction is linked to the original transaction.
- The original transaction state becomes `REVERSED`.
- All original transaction items remain unchanged.
- Sale reversal: each item's cattle receives a new status event from `SOLD` to
  `ON_FARM` on the original sale date.
- Purchase reversal: each item's created cattle receives a new status event from
  `ON_FARM` to `REMOVED` on the original purchase date.

The compensating record retains the original operation, pricing, amounts, and
snapshots; `reversalOfId` identifies its compensating meaning rather than a new
purchase/sale posting. Original detail exposes `reversalId`. The original changes
state/version but keeps its original items. The reversal has its own actor,
timestamp, and `reversalReason`, and cannot itself be reversed.

For example, submit `{"reason": "Posting error"}` to the reversal route with
an idempotency key. A sale whose number has been reused by another operational
animal first returns the duplicate-number warning. Explicit confirmation allows
restoration without renumbering either animal, but later-history blockers still
reject the complete reversal.

## Examples

### Example 1: Purchase by weight

Pricing model: `BY_WEIGHT`
Adjustment: `+12.50`

| Item | Commercial weight | Unit price | Item value |
| --- | --- | --- | --- |
| 1 | 245.60 kg | 4.50 | 1105.20 |
| 2 | 198.40 kg | 4.50 | 892.80 |

```text
subtotal = 1105.20 + 892.80 = 1998.00
total    = 1998.00 + 12.50 = 2010.50
```

### Example 2: Sale by head with optional weight

Pricing model: `BY_HEAD`
Adjustment: `-25.00`

| Item | Commercial weight (optional) | Unit price | Item value |
| --- | --- | --- | --- |
| 1 | 210.00 kg (informational) | 1500.00 | 1500.00 |
| 2 | (omitted) | 1500.00 | 1500.00 |

```text
subtotal = 1500.00 + 1500.00 = 3000.00
total    = 3000.00 - 25.00 = 2975.00
```

The optional weights do not influence the calculation.

### Example 3: Reversal blocker

A purchase posted on June 10 for cattle `C-101` is followed by a weighing on
June 15. Reversing the purchase returns `409` with a blocker record identifying
the later weighing by category `weighing` and its permanent record ID. No state
changes occur.

### Example 4: Client-authored totals are ignored

If a request includes `item_value`, `subtotal`, or `total`, the backend discards
those fields and recalculates from `pricing_model`, `unit_price`,
`commercial_weight`, and `adjustment`.

## Unit-test evidence

All paths below are relative to `tests/unit/`.

| Behavior/example | Passing test |
| --- | --- |
| Head-priced purchase request, creation/status/audit, no weighing | `transaction/test_purchase.py::test_purchase_atomic_snapshots_status_audit_and_replay` |
| Pricing examples 1 and 2, adjustment and rounding | `transaction/test_transaction_domain.py::test_documented_pricing_examples` |
| Immutable snapshots and server totals | `transaction/test_transaction_domain.py::test_states_snapshots_and_server_totals` |
| Later-history blocker example 3 | `transaction/test_reversal.py::test_purchase_weighing_history_blocks_reversal` |
| Ignored calculated fields and rejected structural edits | `routers/test_transaction_openapi.py::test_calculated_fields_are_ignored_and_metadata_structure_conflicts` |
| Versioned metadata and audit evidence | `transaction/test_reversal.py::test_versioned_metadata_correction_and_audit` |
| Omitted description preserved | `transaction/test_transaction_queries.py::test_counterparty_only_metadata_keeps_description` |
| Safe purchase/sale reversal, reason, links, preserved originals | `transaction/test_reversal.py::test_safe_reversal_preserves_items_identity_history_and_replay` |
| Sale reversal after number reuse, warning/confirmation and replay | `transaction/test_reversal.py::test_sale_reversal_warns_on_reused_number_then_confirms_and_replays` |
| Purchase duplicates against existing matches and within batch | `transaction/test_purchase_duplicates.py::test_purchase_confirmation_warning_audit_and_replay` |
| Confirmation does not bypass later history | `transaction/test_reversal.py::test_confirmation_never_bypasses_later_history` |
| Sorted sale locks and rollback | `transaction/test_sale.py::test_sale_sorted_locks_snapshots_totals_audit_and_replay`, `test_sale_failure_after_staging_rolls_back_cattle_and_history` |
| Bounded list/detail behavior | `transaction/test_transaction_queries.py::test_detail_and_stable_bounded_summary_pages` |
| Claim, replay, hash conflict, expiry, no repository commit | `adapters/test_transaction_idempotency.py` |
