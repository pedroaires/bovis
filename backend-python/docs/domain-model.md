# Domain Model

This document defines the shared English vocabulary and business rules for the
replacement backend. These terms are authoritative for source identifiers,
database names, API contracts, errors, logs, tests, and backend documentation.

## Ubiquitous Language

| Term | Definition and usage |
| --- | --- |
| User | An authenticated account identified by a permanent ID and normalized email address. A user can be active or disabled and can have administrator authority. Business commands derive their actor from the authenticated user. |
| Breed | An explicitly managed catalog entry with a permanent ID, unique normalized name, and display name. Cattle and purchase items reference an existing breed by ID; they never create one from free text. |
| Cattle | One retained animal record. Its generated permanent ID is its identity; its cattle number is a reusable operational label. The record also owns its breed, origin, registration date, current lifecycle status, metadata, version, timestamps, and optional archival timestamp. `cattle` is used as both the singular domain noun and the collective noun. |
| Cattle number | A reusable farm-facing label, not identity. Operational duplicates require explicit confirmation during registration, purchase, or sale reversal and are audited; inactive-number reuse needs no confirmation. Commands and relationships use the permanent cattle ID. |
| Origin | How cattle entered the registry: `DIRECT_REGISTRATION` or `PURCHASE`. Origin is assigned once and is immutable. |
| Lifecycle status | The cattle's business state: `ON_FARM`, `SOLD`, `DEAD`, or `REMOVED`. Status changes only through a named lifecycle operation and every change appends a cattle status event. |
| Cattle status event | An append-only lifecycle fact containing previous status when applicable, new status, effective date, reason, actor, recorded timestamp, and a related transaction when applicable. The ordered events define the cattle lifecycle timeline. |
| Operational cattle | Cattle that is both unarchived and `ON_FARM`. Only operational cattle reserves its cattle number and is eligible for sale. |
| Archival | Independent visibility metadata represented by `archivedAt`. Archival excludes cattle from default operational lists but never changes lifecycle status, identity, or history. Direct lookup by permanent ID still returns archived cattle. |
| Effective date | The business date on which registration, purchase, sale, death, reversal, weighing, or treatment takes effect. It cannot be in the future and is evaluated against the complete lifecycle timeline rather than only current status. |
| On-farm interval | A date interval beginning with an event that establishes `ON_FARM` and ending with a transition to `SOLD`, `DEAD`, or `REMOVED`. A weighing or treatment is valid only when its effective date falls in such an interval. |
| Weighing | An independent herd measurement with cattle ID, date, positive decimal weight, optional description, version, actor, and timestamps. At most one weighing exists for cattle on a calendar date. A weighing is never created, owned, changed, or deleted by a transaction. |
| Medication | An explicitly managed catalog entry with a permanent ID, unique normalized name, display name, active flag, and optional notes. A treatment item references an existing medication by ID. |
| Treatment | An auditable health record for cattle on an administration date, containing a description, optional veterinarian and withdrawal date, actor, version, timestamps, and one or more treatment items. It is independent from weighings. |
| Treatment item | One medication administration within a treatment. It references an existing medication and records a positive dosage, unit, optional route, and optional notes. |
| Transaction | An atomic posted commercial operation, either `PURCHASE` or `SALE`, with pricing model `BY_WEIGHT` or `BY_HEAD` and state `POSTED` or `REVERSED`. There are no draft or cancellation states. |
| Transaction item | An immutable commercial snapshot for one cattle record. It stores the permanent cattle ID, cattle number, breed name, optional commercial weight, unit price, and server-calculated item value as they were at posting time. |
| Pricing model | The rule used to calculate each transaction item: `BY_WEIGHT` multiplies a required positive commercial weight by unit price; `BY_HEAD` uses the per-head unit price and permits an optional informational commercial weight. |
| Adjustment | An explicit signed monetary amount applied once to a transaction subtotal. It can represent an addition when positive or a deduction when negative. It is input; it is not a client-authored subtotal or total. |
| Reversal | A compensating transaction linked one-to-one to an original posted transaction. It marks the original `REVERSED`, preserves all original data, and appends lifecycle history. A sale reversal restores cattle to `ON_FARM`; a purchase reversal changes created cattle to `REMOVED`. |
| Reversal blocker | A later lifecycle event, transaction, weighing, or treatment associated with any original transaction item. Its presence prevents automatic reversal and is reported by category and permanent record ID. |
| Audit event | Durable evidence of a committed material command. It records actor, English action, entity type and ID, request ID, timestamp, required reason, prior state, new state, and related transaction when applicable. A rolled-back command does not leave a success audit event. |
| Idempotency key | A client-provided token required for purchase, sale, weighing batch, and reversal commands. It is scoped to user and operation and bound to a canonical request hash. |
| Idempotency record | The stored request hash, original response status and body, and expiry for an idempotency key. An identical retry returns the original result; reuse with a different payload is a conflict. |
| Actor | The authenticated user responsible for a command or audit event. Actor identity comes from the access token and is never accepted from a business payload. |
| Version | An optimistic-concurrency value supplied when correcting mutable metadata. A stale version causes a conflict rather than overwriting newer state. |

## Naming Rules

- Use the terms and uppercase enum values above consistently across all backend
  layers.
- Use `cattleId` for permanent identity and `cattleNumber` for the reusable label
  in API fields; use `cattle_id` and `cattle_number` in Python and database
  identifiers.
- Use `weight` only for a weighing measurement and `commercialWeight` or
  `commercial_weight` for a transaction snapshot when the distinction matters.
- Use `date` only where the containing resource makes the meaning unambiguous;
  otherwise use names such as `registrationDate`, `administrationDate`, and
  `effectiveDate`.
- Do not introduce translated aliases, compatibility fields, or terms inherited
  from the replaced backend.

## Cattle Lifecycle

Lifecycle history is append-only. Events are evaluated by effective date and,
when dates are equal, by creation order. A reversal appends a compensating event
on the original transaction's effective date after that transaction's event; it
does not remove or rewrite the original event.

### Transition Table

| Operation | Required prior status | New status | Additional eligibility | Effective date |
| --- | --- | --- | --- | --- |
| Direct registration | No cattle record | `ON_FARM` | Existing breed ID, number unused operationally or duplicate explicitly confirmed | Supplied registration date |
| Purchase | No cattle record | `ON_FARM` | Existing breed ID for every item, operational duplicates explicitly confirmed | Purchase date |
| Sale | `ON_FARM` | `SOLD` | Cattle IDs are distinct, unarchived, currently `ON_FARM`, and locked in sorted permanent-ID order | Sale date |
| Death | `ON_FARM` | `DEAD` | A reason is required | Supplied death date |
| Sale reversal | `SOLD` as established by the original sale | `ON_FARM` | Original sale is `POSTED`, has no reversal, and every item has no later history | Original sale date, ordered after the sale event |
| Purchase reversal | `ON_FARM` as established by the original purchase | `REMOVED` | Original purchase is `POSTED`, has no reversal, and every created cattle record has no history after its purchase creation events | Original purchase date, ordered after the purchase event |

The following transitions are rejected:

- Generic metadata updates cannot change lifecycle status.
- Sale from `SOLD`, `DEAD`, or `REMOVED` is invalid. Sale of archived cattle is
  invalid even if its lifecycle status is `ON_FARM`.
- Death from `SOLD`, `DEAD`, or `REMOVED`, or on a date outside an `ON_FARM`
  interval, is invalid.
- Sale reversal from cattle not made `SOLD` by that sale is invalid. A reversal
  is also invalid if one already exists.
- Purchase reversal from cattle no longer in the purchase-created `ON_FARM`
  state is invalid. A reversal is also invalid if one already exists.
- No operation transitions cattle out of `DEAD` or `REMOVED`. There is no
  physical cattle deletion.
- Archiving and unarchiving do not create lifecycle transitions. They preserve
  the current status and all status events.

### Shared Effective-Date Rules

1. Every business date is a calendar date and must not be later than the
   server's current business date. A future date is a `400` validation error and
   the command writes nothing.
2. Registration and purchase establish the first `ON_FARM` event. Their dates
   cannot precede the cattle record because no earlier cattle history exists.
3. A proposed sale or death date must fall in an `ON_FARM` interval. It is
   rejected with `409` if it is before registration, outside that interval, or
   would make a later lifecycle event, transaction, weighing, or treatment
   inconsistent. Sale also requires the cattle to be currently `ON_FARM` and
   unarchived.
4. Sale reversal and purchase reversal use the original transaction date for
   their compensating cattle status events. The original transaction's own
   events are not blockers. Any other event after the original posting for any
   item blocks the complete reversal; all cattle and transaction changes then
   remain untouched.
5. A weighing date or treatment administration date is valid exactly when it
   falls in an `ON_FARM` interval. This timeline check applies even when the
   cattle is currently `SOLD`, `DEAD`, `REMOVED`, or archived, so valid
   historical entries remain possible.
6. A weighing or treatment is rejected before registration or after an
   effective sale, death, or removal. Future or malformed dates are `400`
   validation errors; dates that conflict with retained lifecycle history are
   `409` state conflicts. The complete batch, group, or treatment command is
   atomic when any item fails.
7. Weighing adds the independent rule of at most one record per permanent
   cattle ID and calendar date. Treatment adds the independent rules that at
   least one item is required and every item references an existing medication
   with positive dosage and a unit.

### Timeline Examples

- Direct registration on March 1 followed by a weighing on March 10 is valid.
  A weighing on February 28 or on a future date is rejected.
- Purchase on April 1 followed by sale on April 20 creates one `ON_FARM`
  interval from April 1 through the instant before the sale transition. A
  treatment dated April 10 remains valid after the cattle is sold; one dated
  April 21 is rejected.
- A proposed death on May 10 is rejected when a weighing, treatment,
  transaction, or lifecycle event already exists after May 10 and would no
  longer fall in a valid interval.
- Reversing a sale with no later history appends `SOLD` to `ON_FARM` on the sale
  date after the sale event. The resulting timeline allows later on-farm
  activity without erasing the sale or its reversal.
- Reversing a purchase with no later history appends `ON_FARM` to `REMOVED` on
  the purchase date after the creation event. The permanent cattle record and
  both events remain retained, but no on-farm activity is valid after purchase.
