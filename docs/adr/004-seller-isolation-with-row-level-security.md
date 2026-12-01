# ADR 004: Seller isolation with PostgreSQL Row Level Security

Status: accepted

## Context

Sellers may use the dashboards and the copilot, but only on their own data. The copilot executes
queries produced by a language model, so application-level filtering alone is a weak guarantee.

## Decision

* Enforce isolation in the database. Policies with `FORCE ROW LEVEL SECURITY` protect the order
  items, orders, payments, reviews, customers, products, sellers and review chunks.
* The caller scope is two transaction-local settings, `app.role` and `app.seller_id`, applied at
  the start of each request transaction with bound parameters.
* The API and agent tools connect as non-owner roles without `BYPASSRLS`. The migration owner is
  exempt through `session_user`, which also keeps the definer-rights analytics views correct.
* Missing or unknown scope returns no rows.

## Consequences

* Isolation holds for every query path, including generated SQL, as long as the scope is applied.
* Settings are session variables, so SQL running on the same connection could change them. The
  agent layer must allowlist SQL before execution (Phase 4). This is recorded in
  `docs/SECURITY.md`.
* Policies add a subquery for tables reached through order items. The dataset is small, and the
  policy functions are evaluated once per statement (`SELECT` wrapper). Measure again in Phase 12.
* Every new table that holds seller data needs a policy. The endpoint scan in
  `tests/api/test_rls.py` and the `FORCE` check guard against omissions.
