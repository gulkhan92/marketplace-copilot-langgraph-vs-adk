# ADR 003: Authentication token strategy

Status: accepted

## Context

The web client is a single-page application served from a different origin than the API during
development. The platform holds commercial data, so a stolen credential must have a short useful
life and token theft must be detectable.

## Decision

* Short-lived access JWT (15 minutes, HS256) kept in client memory and sent as a bearer token.
* Opaque refresh token in an httpOnly, SameSite=Strict, Secure cookie scoped to `/api/v1/auth`,
  rotated on every use, stored only as a SHA-256 digest, grouped in token families.
* Reuse of a rotated token revokes the entire family and writes an audit entry.
* Cookie-authenticated endpoints require a custom header and an allowed origin as CSRF defense.
* Role, seller scope and account status are read from the database on every request. Token
  claims are informational.
* Passwords use argon2id.

## Consequences

* A token in memory is not reachable through cross-site scripting persistence, and the cookie is
  not readable by scripts.
* Role changes and deactivation apply immediately at the cost of one indexed lookup per request.
* The refresh endpoint must not be called concurrently with the same cookie: a duplicate request
  is treated as reuse. Clients serialize refresh calls.
* Access tokens cannot be revoked before expiry, which is bounded at 15 minutes and mitigated by
  the per-request account check.
* HS256 with a single secret is sufficient for one service. A multi-service deployment would move
  to asymmetric keys.
