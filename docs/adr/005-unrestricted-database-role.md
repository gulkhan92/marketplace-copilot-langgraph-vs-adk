# ADR 005: A separate database role for unrestricted requests

Status: accepted

## Context

ADR 004 enforces seller isolation with Row Level Security policies that read two session
settings. Measured on a synthetic warehouse of the size of the public dataset (99,000 orders,
159,000 items), the same analytical query took 4 to 8 ms without policies and 130 to 340 ms with
them, for a caller who is allowed to see every row. In the worst case (a view that joins orders
and sellers) the planner chose nested loops from misestimated policy filters and the query took
90 seconds. Rewriting the policies (plain column predicates, evaluated once per statement,
parallel-safe helper functions) did not remove the effect, because the planner cannot see that the
policy condition is true for the caller.

## Decision

* Add the login role `app_full`. It is a member of `app_user` (it inherits the same privileges),
  owns no objects and has the `BYPASSRLS` attribute.
* The API picks the connection pool from the role stored in the database: sellers use `app_user`,
  every other role uses `app_full`. If no `APP_FULL_PASSWORD` is configured everything uses
  `app_user`, which stays correct and only slower.
* Seller requests still run under the policies, on a small slice of rows, where they cost 5 to
  15 ms.

## Consequences

* Unrestricted analytics run at the speed of the underlying views.
* A defect that routed a seller request to `app_full` would bypass isolation. The choice is one
  line in `Database.scoped`, and `tests/api/test_roles.py` and `tests/api/test_rls.py` verify it.
* A compromised API process holds credentials for both pools. The scope settings could already be
  changed by any SQL running on a connection (see `docs/SECURITY.md`), so this does not widen the
  attack surface of SQL injection, but it does mean the API process is trusted with both roles.
* The agent SQL role `agent_ro` keeps the policies. An unrestricted counterpart can be added in
  Phase 4 if agent queries for administrators need it.
