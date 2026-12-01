"""Role based access control: permission matrix, admin endpoints, documentation consistency."""

from __future__ import annotations

import re
from pathlib import Path

import psycopg
import pytest
from marketplace_api.security.permissions import MATRIX, Permission, Role

from .conftest import bearer, login, token_for

pytestmark = pytest.mark.db

ROLES = ["admin", "analyst", "seller", "viewer"]
# endpoint -> roles that may call it
ACCESS = {
    "/api/v1/admin/users": {"admin"},
    "/api/v1/admin/audit-log": {"admin"},
    "/api/v1/me/data-scope": {"admin", "analyst", "seller", "viewer"},
    "/api/v1/auth/me": {"admin", "analyst", "seller", "viewer"},
}


@pytest.mark.parametrize("path", sorted(ACCESS))
@pytest.mark.parametrize("role", ROLES)
async def test_endpoint_access_matrix(client, path: str, role: str) -> None:
    token = await token_for(client, role)
    response = await client.get(path, headers=bearer(token))
    expected = 200 if role in ACCESS[path] else 403
    assert response.status_code == expected, (path, role, response.text)
    if expected == 403:
        assert response.headers["content-type"].startswith("application/problem+json")


@pytest.mark.parametrize("path", sorted(ACCESS))
async def test_endpoints_require_authentication(client, path: str) -> None:
    assert (await client.get(path)).status_code == 401


def test_security_document_matches_the_permission_matrix() -> None:
    doc = (Path(__file__).resolve().parents[2] / "docs" / "SECURITY.md").read_text(encoding="utf-8")
    rows = {}
    for line in doc.splitlines():
        match = re.match(r"^\|\s*`([a-z]+:[a-z]+)`\s*\|(.*)\|\s*$", line)
        if match:
            marks = [cell.strip() for cell in match.group(2).split("|")]
            rows[match.group(1)] = marks
    assert set(rows) == {p.value for p in Permission}
    order = [Role.ADMIN, Role.ANALYST, Role.SELLER, Role.VIEWER]
    for permission, marks in rows.items():
        for role, mark in zip(order, marks, strict=True):
            assert (mark.startswith("yes")) == (Permission(permission) in MATRIX[role]), (
                permission,
                role,
            )


async def test_admin_can_create_and_manage_users(client, owner_dsn) -> None:
    token = await token_for(client, "admin")
    headers = bearer(token)
    created = await client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={
            "email": "New.User@example.com",
            "display_name": "New User",
            "role": "viewer",
            "password": "a-long-demo-password-9",
        },
    )
    assert created.status_code == 201, created.text
    user = created.json()
    assert user["email"] == "new.user@example.com" and "password" not in str(user)
    new_login = await login(client, "new.user@example.com", "a-long-demo-password-9")
    assert new_login.status_code == 200

    changed = await client.patch(
        f"/api/v1/admin/users/{user['user_id']}", headers=headers, json={"role": "analyst"}
    )
    assert changed.status_code == 200 and changed.json()["role"] == "analyst"
    log = (
        await client.get(
            "/api/v1/admin/audit-log", headers=headers, params={"action": "role_change"}
        )
    ).json()
    assert log and log[0]["detail"] == {"from": "viewer", "to": "analyst"}

    off = await client.patch(
        f"/api/v1/admin/users/{user['user_id']}", headers=headers, json={"is_active": False}
    )
    assert off.status_code == 200
    assert (
        await login(client, "new.user@example.com", "a-long-demo-password-9")
    ).status_code == 401
    with psycopg.connect(owner_dsn) as conn:
        open_tokens = conn.execute(
            "SELECT count(*) FROM app.refresh_tokens WHERE user_id = %s AND revoked_at IS NULL",
            (user["user_id"],),
        ).fetchone()[0]
        conn.execute("DELETE FROM app.users WHERE user_id = %s", (user["user_id"],))
        conn.commit()
    assert open_tokens == 0


async def test_admin_user_validation(client, demo_users) -> None:
    headers = bearer(await token_for(client, "admin"))
    base = {"display_name": "X", "password": "a-long-demo-password-9"}
    short = await client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={**base, "email": "a@example.com", "role": "viewer", "password": "tooshort1"},
    )
    assert short.status_code == 422 and "tooshort1" not in short.text
    seller_without_scope = await client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={**base, "email": "b@example.com", "role": "seller"},
    )
    assert seller_without_scope.status_code == 422
    scope_on_viewer = await client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={
            **base,
            "email": "c@example.com",
            "role": "viewer",
            "seller_id": demo_users["own_seller"],
        },
    )
    assert scope_on_viewer.status_code == 422
    bad_role = await client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={**base, "email": "d@example.com", "role": "root"},
    )
    assert bad_role.status_code == 422
    duplicate = await client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={**base, "email": "ADMIN@example.com", "role": "viewer"},
    )
    assert duplicate.status_code == 409
    unknown_seller = await client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={**base, "email": "e@example.com", "role": "seller", "seller_id": "does-not-exist"},
    )
    assert unknown_seller.status_code == 409


async def test_administrators_cannot_demote_or_deactivate_themselves(client) -> None:
    headers = bearer(await token_for(client, "admin"))
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    for body in ({"role": "viewer"}, {"is_active": False}):
        response = await client.patch(
            f"/api/v1/admin/users/{me['user_id']}", headers=headers, json=body
        )
        assert response.status_code == 409


async def test_non_admins_cannot_manage_users(client) -> None:
    headers = bearer(await token_for(client, "analyst"))
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    assert (
        await client.patch(
            f"/api/v1/admin/users/{me['user_id']}", headers=headers, json={"role": "admin"}
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/admin/users",
            headers=headers,
            json={
                "email": "z@example.com",
                "display_name": "Z",
                "role": "admin",
                "password": "a-long-demo-password-9",
            },
        )
    ).status_code == 403


async def test_update_unknown_user_returns_404(client) -> None:
    headers = bearer(await token_for(client, "admin"))
    response = await client.patch(
        "/api/v1/admin/users/00000000-0000-0000-0000-000000000000",
        headers=headers,
        json={"is_active": False},
    )
    assert response.status_code == 404


async def test_audit_log_pagination_and_limits(client) -> None:
    headers = bearer(await token_for(client, "admin"))
    page = (
        await client.get("/api/v1/admin/audit-log", headers=headers, params={"limit": 2})
    ).json()
    assert len(page) <= 2
    if len(page) == 2:
        older = (
            await client.get(
                "/api/v1/admin/audit-log",
                headers=headers,
                params={"limit": 2, "before_id": page[-1]["audit_id"]},
            )
        ).json()
        assert all(e["audit_id"] < page[-1]["audit_id"] for e in older)
    assert (
        await client.get("/api/v1/admin/audit-log", headers=headers, params={"limit": 0})
    ).status_code == 422
