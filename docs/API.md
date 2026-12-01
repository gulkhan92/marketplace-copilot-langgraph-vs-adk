# API reference (Phase 2)

Base path: `/api/v1`. The interactive OpenAPI documentation is served at `/docs` and `/redoc`
outside production. Errors use RFC 7807 problem details (`application/problem+json`) with the
fields `type`, `title`, `status`, `detail`, `instance` and `request_id`.

Run the API with `make api` (default `http://127.0.0.1:8080`). Create the demo accounts with
`make db-seed` after `make data-load`.

## Authentication flow for clients

1. `POST /auth/login` with `{"email", "password"}` returns `{"access_token", "token_type",
   "expires_in"}` and sets the refresh cookie.
2. Send `Authorization: Bearer <access_token>` on every request. Keep the token in memory only.
3. Before the token expires (or after a `401`), call `POST /auth/refresh` with credentials
   included and the header `X-CSRF-Protection: 1`. The response carries a new access token and a
   rotated refresh cookie.
4. `POST /auth/logout` (same header) revokes the session.

Reusing an already rotated refresh token revokes the whole session family, so a client must
never send two refresh requests with the same cookie at the same time.

## Endpoints

| Method and path | Permission | Description |
|---|---|---|
| `GET /health/live` | none | Liveness probe |
| `GET /health/ready` | none | Readiness probe (database and schema) |
| `POST /auth/login` | none | Sign in. Rate limited, with progressive backoff |
| `POST /auth/refresh` | refresh cookie and CSRF header | Rotate the refresh token, issue an access token |
| `POST /auth/logout` | refresh cookie and CSRF header | Revoke the session |
| `GET /auth/me` | any signed-in user | Profile and permissions |
| `GET /me/data-scope` | `analytics:read` | Row counts visible to the caller (Row Level Security) |
| `GET /admin/users` | `users:manage` | List users |
| `POST /admin/users` | `users:manage` | Create a user |
| `PATCH /admin/users/{user_id}` | `users:manage` | Change role, seller scope, name or status |
| `GET /admin/audit-log` | `audit:read` | Read the audit log (`limit`, `before_id`, `action`) |

Analytics, review search, copilot and lab endpoints are added in later phases and follow the same
conventions: a permission dependency plus the scoped database session.

## Adding an endpoint

* Declare access with `Depends(require_permission(Permission.X))`.
* Use `get_scoped_db` for any query on warehouse or review data, so the transaction carries the
  caller scope and Row Level Security applies. Use `get_db` only for accounts, tokens and the
  audit log.
* Document error responses with `problem_responses(...)`.
* Parameterless `GET` endpoints are checked automatically by the seller isolation test in
  `tests/api/test_rls.py`.
