# Identity and Access Control

This document describes user accounts, authentication, token lifecycle, and
administrator authorization for the Bovis backend.

## Overview

The backend uses email/password authentication with Argon2 password hashes,
short-lived signed JWT access tokens, and rotating opaque refresh tokens. All
endpoints, fields, error codes, and backend-generated messages are in English.

## Bootstrap

The first administrator account must be created with the CLI. The command is
refused if any user already exists, even if that user is disabled.

```bash
# Recommended: provide the password through the environment to avoid shell history.
export BOVIS_BOOTSTRAP_PASSWORD="a-strong-admin-password"
uv run python -m bovis bootstrap-admin \
  --email admin@example.com \
  --display-name "Farm Administrator"

# Alternative: pass --password directly (not recommended for shared shells).
uv run python -m bovis bootstrap-admin \
  --email admin@example.com \
  --display-name "Farm Administrator" \
  --password "a-strong-admin-password"
```

The password must be at least 8 characters. Bootstrap fails with an English
error when a user already exists.

The local full-stack Docker Compose configuration runs this command through a
one-shot bootstrap service after the API is healthy. Set
`BOVIS_BOOTSTRAP_PASSWORD` in the ignored root `.env` file before starting
Compose. Its `--if-missing` mode exits successfully without changing existing
accounts, so restarting the stack is safe; it never resets or replaces a
password.

After creating an administrator, use `python -m bovis seed-demo` in development
to add sample cattle and transaction data for trying the application.

## Credentials

### Login

`POST /api/v1/auth/login`

Request body:

```json
{
  "email": "user@example.com",
  "password": "a-strong-password"
}
```

Response body on success:

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "refresh_token": "opaque-refresh-token-value",
  "user": {
    "id": 1,
    "email": "user@example.com",
    "display_name": "User Name",
    "is_admin": false,
    "active": true,
    "version": 1
  }
}
```

The API returns `401` for invalid credentials or disabled accounts without
revealing which condition occurred. Passwords and tokens are never logged.

### Password policy

The minimum password length is 8 characters. Argon2id hashes are stored; the
plaintext password is never persisted or returned.

## Token rotation

### Refresh

`POST /api/v1/auth/refresh`

Request body:

```json
{
  "refresh_token": "opaque-refresh-token-value"
}
```

Response body on success:

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "refresh_token": "new-opaque-refresh-token-value",
  "user": {
    "id": 1,
    "email": "user@example.com",
    "display_name": "User Name",
    "is_admin": false,
    "active": true,
    "version": 1
  }
}
```

Each refresh revokes the presented refresh token and returns a new token pair.
Reusing a revoked token returns `401` and revokes the entire refresh-token
family. Family identifiers are generated independently; the plaintext refresh
token is never stored in the token column or family metadata. Reuse revocation
is committed before the `401` response is returned, while unexpected failures
during refresh still roll back.

### Logout

`POST /api/v1/auth/logout`

Request body:

```json
{
  "refresh_token": "opaque-refresh-token-value"
}
```

Logout revokes the presented refresh token. Already-issued access tokens remain
valid only until their configured expiry.

## Current user

`GET /api/v1/auth/me`

Response body:

```json
{
  "id": 1,
  "email": "user@example.com",
  "display_name": "User Name",
  "is_admin": false,
  "active": true,
  "version": 1
}
```

This endpoint requires a valid bearer access token.

## User management

User-management endpoints require an administrator bearer token.

### List users

`GET /api/v1/users`

Returns a list of user objects in the same shape as `/api/v1/auth/me`.

### Create user

`POST /api/v1/users`

Request body:

```json
{
  "email": "newuser@example.com",
  "display_name": "New User",
  "password": "a-strong-password",
  "is_admin": false
}
```

Response body:

```json
{
  "id": 2,
  "email": "newuser@example.com",
  "display_name": "New User",
  "is_admin": false,
  "active": true,
  "version": 1
}
```

Creating a user with a duplicate normalized email returns `409`.

### Update user

`PATCH /api/v1/users/{user_id}`

Request body:

```json
{
  "display_name": "Updated Name",
  "is_admin": false,
  "active": false
}
```

Setting `active` to `false` disables the account. Setting it to `true` enables
it. The response reflects the updated user state.

## User disablement

Disabled users cannot log in or refresh their sessions. Existing access tokens
remain valid until expiry. Disabling a user does not delete the account or its
history. A disabled administrator still blocks bootstrap-admin re-creation.

## Authorization errors

| Situation | HTTP status | English code |
| --- | --- | --- |
| Missing or invalid access token | 401 | `AUTHENTICATION_FAILED` |
| Reused/revoked refresh token | 401 | `REFRESH_REUSE` |
| Non-admin calls admin endpoint | 403 | `NOT_PERMITTED` |
| Target user not found | 404 | `USER_NOT_FOUND` |
| Duplicate email | 409 | `EMAIL_IN_USE` |
| Too many failed logins | 429 | `RATE_LIMITED` |
| Invalid input | 422 | `VALIDATION_ERROR` |

All error responses follow the shared problem-detail JSON shape used across
`/api/v1` endpoints.

## Security notes

- Refresh tokens are opaque random values. Only SHA-256 hashes are persisted.
- Access tokens are signed JWTs containing `sub`, `user_id`, and `is_admin`.
- Argon2id is used for password hashing.
- Login attempts are rate-limited per normalized email without logging passwords
  or tokens.
- The `Authorization: Bearer <access_token>` header is required for protected
  routes.

## OpenAPI

When `BOVIS_EXPOSE_OPENAPI=true`, the interactive documentation at `/docs` and
the schema at `/openapi.json` include all identity paths, English schemas,
bearer security declarations, and response models.
