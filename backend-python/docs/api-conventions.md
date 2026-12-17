# Shared API Conventions

Business endpoints require `Authorization: Bearer <access-token>`. Only login,
refresh, logout, and health probes are public. Administrator user management
requires an active administrator. Actors never come from business payloads.

## Lists

Catalog, cattle search, status history, measurement history, treatment history,
transaction lists, herd summary, and daily weighing summaries accept one-based
`page` and positive `size`. Omitted sizes use `BOVIS_DEFAULT_PAGE_SIZE`; excessive
sizes are capped at `BOVIS_MAX_PAGE_SIZE`. Invalid shapes return `422`.
Responses contain `items`, `total`, `page`, and the effective `size`.
Empty or out-of-range pages return empty items and retain the matching total.

Catalogs and cattle search sort by permanent ID ascending. Status history sorts
by effective date, creation time, then ID ascending. Weighing/treatment histories
and transactions sort by business date then ID descending. Daily summaries sort
by date descending; herd summaries sort by cattle ID ascending.
Enum filters are validated against the OpenAPI enums; booleans, dates, and
numbers use typed query parsing. Repeated matrix dates use repeated `dates`
query parameters rather than a comma-separated string.

## Corrections And Replay

Metadata corrections for users, cattle, medications, treatments, weighings,
and transactions require a positive `version`; stale values return
`409 STALE_VERSION`. Single weighing deletion also requires the current version.
Read the current version again before retrying a stale edit.

Purchase, sale, reversal, and weighing-batch requests require `Idempotency-Key`,
a nonblank string of at most 255 characters. Keys are scoped to actor and
operation. Identical successful retries replay the original result; changing
the payload of a completed key returns `409`. Failed commands and
duplicate-confirmation warnings roll back their claims.

## Errors

Errors use `application/problem+json`, with `type`, `title`, `status`, `code`,
`detail`, `instance`, `requestId`, and `errors`. Request-shape errors return
`422 REQUEST_VALIDATION_ERROR`; business validation returns `400`; state,
version, and replay conflicts return `409`. Unexpected failures return a generic
`500` without internal details. `X-Request-ID` correlates the response and logs.
Validation errors contain field locations, messages, and codes, never raw input.

Python transport fields generally accept snake_case or camelCase and serialize
business records as camelCase; identity records retain snake_case. The explicit
`confirm_duplicate_numbers` acknowledgement always retains its snake_case name.
The error correlation field is always `requestId`. Use generated OpenAPI for
the exact field spelling of each operation.
