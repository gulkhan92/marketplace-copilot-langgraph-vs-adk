"""Authentication flows: login, refresh rotation, reuse detection, logout, throttling, audit."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import jwt
import psycopg
import pytest
from marketplace_api.security.tokens import create_access_token

from .conftest import CSRF, PASSWORDS, bearer, login, make_settings, token_for

pytestmark = pytest.mark.db

ANALYST = "analyst@example.com"


def refresh_cookie(client) -> str | None:
    return client.cookies.get("refresh_token")


async def test_login_success_sets_hardened_cookie(make_client) -> None:
    client = await make_client(cookie_secure=True)
    response = await client.post(
        "/api/v1/auth/login", json={"email": ANALYST, "password": PASSWORDS["analyst"]}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == 900
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
    assert "path=/api/v1/auth" in cookie
    assert "refresh_token" not in body


async def test_login_is_case_insensitive_on_email(client) -> None:
    response = await login(client, ANALYST.upper(), PASSWORDS["analyst"])
    assert response.status_code == 200


async def test_failed_logins_do_not_reveal_whether_the_account_exists(client) -> None:
    wrong = await login(client, ANALYST, "wrong-password-123")
    unknown = await login(client, "nobody@example.com", "wrong-password-123")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.headers["content-type"].startswith("application/problem+json")
    keys = ("type", "title", "status", "detail")
    assert {k: wrong.json()[k] for k in keys} == {k: unknown.json()[k] for k in keys}
    assert "refresh_token" not in wrong.headers.get("set-cookie", "")


async def test_inactive_account_cannot_log_in(client, owner_dsn) -> None:
    with psycopg.connect(owner_dsn) as conn:
        conn.execute("UPDATE app.users SET is_active = false WHERE email = 'viewer@example.com'")
        conn.commit()
    try:
        response = await login(client, "viewer@example.com", PASSWORDS["viewer"])
        assert response.status_code == 401
    finally:
        with psycopg.connect(owner_dsn) as conn:
            conn.execute("UPDATE app.users SET is_active = true WHERE email = 'viewer@example.com'")
            conn.commit()


async def test_passwords_and_refresh_tokens_are_stored_hashed(client, owner_dsn) -> None:
    await login(client, ANALYST, PASSWORDS["analyst"])
    raw = refresh_cookie(client)
    with psycopg.connect(owner_dsn) as conn:
        pw_hash = conn.execute(
            "SELECT password_hash FROM app.users WHERE email = %s", (ANALYST,)
        ).fetchone()[0]
        stored = [
            r[0] for r in conn.execute("SELECT token_hash FROM app.refresh_tokens").fetchall()
        ]
    assert pw_hash.startswith("$argon2id$")
    assert raw not in stored and hashlib.sha256(raw.encode()).hexdigest() in stored


async def test_me_requires_a_valid_token(client, settings) -> None:
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=bearer("garbage"))).status_code == 401
    forged = jwt.encode({"sub": "x"}, "another-secret-another-secret-0123456789", algorithm="HS256")
    assert (await client.get("/api/v1/auth/me", headers=bearer(forged))).status_code == 401
    response = await client.get("/api/v1/auth/me")
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["content-type"].startswith("application/problem+json")


async def test_me_returns_profile_and_permissions(client) -> None:
    token = await token_for(client, "seller")
    body = (await client.get("/api/v1/auth/me", headers=bearer(token))).json()
    assert body["role"] == "seller" and body["seller_id"]
    assert "copilot:use" in body["permissions"] and "users:manage" not in body["permissions"]


async def test_expired_access_token_is_rejected(client, settings, owner_dsn) -> None:
    with psycopg.connect(owner_dsn) as conn:
        uid = conn.execute("SELECT user_id FROM app.users WHERE email = %s", (ANALYST,)).fetchone()[
            0
        ]
    old = create_access_token(
        settings, uid, "analyst", None, datetime.now(UTC) - timedelta(hours=1)
    )
    assert (await client.get("/api/v1/auth/me", headers=bearer(old.token))).status_code == 401


async def test_role_comes_from_the_database_not_the_token(client, settings, owner_dsn) -> None:
    """A token that claims admin does not grant admin when the account is a viewer."""
    with psycopg.connect(owner_dsn) as conn:
        uid = conn.execute(
            "SELECT user_id FROM app.users WHERE email = 'viewer@example.com'"
        ).fetchone()[0]
    claimed = create_access_token(settings, uid, "admin", None)
    assert (
        await client.get("/api/v1/admin/users", headers=bearer(claimed.token))
    ).status_code == 403


async def test_refresh_requires_csrf_header_and_allowed_origin(client) -> None:
    await login(client, ANALYST, PASSWORDS["analyst"])
    assert (await client.post("/api/v1/auth/refresh")).status_code == 403
    bad_origin = await client.post(
        "/api/v1/auth/refresh", headers={**CSRF, "Origin": "https://evil.example"}
    )
    assert bad_origin.status_code == 403
    ok = await client.post(
        "/api/v1/auth/refresh", headers={**CSRF, "Origin": "http://localhost:5173"}
    )
    assert ok.status_code == 200


async def test_logout_requires_csrf_header(client) -> None:
    await login(client, ANALYST, PASSWORDS["analyst"])
    assert (await client.post("/api/v1/auth/logout")).status_code == 403


async def test_refresh_rotates_the_token(client) -> None:
    await login(client, ANALYST, PASSWORDS["analyst"])
    first = refresh_cookie(client)
    response = await client.post("/api/v1/auth/refresh", headers=CSRF)
    assert response.status_code == 200
    second = refresh_cookie(client)
    assert second and second != first
    new_access = response.json()["access_token"]
    assert (await client.get("/api/v1/auth/me", headers=bearer(new_access))).status_code == 200


async def test_reuse_of_a_rotated_token_revokes_the_whole_family(client, owner_dsn) -> None:
    await login(client, ANALYST, PASSWORDS["analyst"])
    stolen = refresh_cookie(client)
    await client.post("/api/v1/auth/refresh", headers=CSRF)  # legitimate rotation
    current = refresh_cookie(client)
    assert current != stolen
    # The attacker replays the old token.
    client.cookies.set("refresh_token", stolen, path="/api/v1/auth")
    replay = await client.post("/api/v1/auth/refresh", headers=CSRF)
    assert replay.status_code == 401
    # The legitimate current token is now revoked as well.
    client.cookies.clear()
    client.cookies.set("refresh_token", current, path="/api/v1/auth")
    assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 401
    with psycopg.connect(owner_dsn) as conn:
        actions = [r[0] for r in conn.execute("SELECT action FROM app.audit_log").fetchall()]
    assert "refresh_reuse_detected" in actions


async def test_logout_revokes_the_family_and_clears_the_cookie(client) -> None:
    await login(client, ANALYST, PASSWORDS["analyst"])
    token = refresh_cookie(client)
    response = await client.post("/api/v1/auth/logout", headers=CSRF)
    assert response.status_code == 204
    assert "max-age=0" in response.headers["set-cookie"].lower()
    client.cookies.set("refresh_token", token, path="/api/v1/auth")
    assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 401
    assert (await client.post("/api/v1/auth/logout", headers=CSRF)).status_code == 204  # idempotent


async def test_refresh_without_cookie_and_with_unknown_cookie(client) -> None:
    assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 401
    client.cookies.set("refresh_token", "unknown-token-value", path="/api/v1/auth")
    assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 401


async def test_expired_refresh_token_is_rejected(client, owner_dsn) -> None:
    await login(client, ANALYST, PASSWORDS["analyst"])
    with psycopg.connect(owner_dsn) as conn:
        conn.execute("UPDATE app.refresh_tokens SET expires_at = now() - interval '1 minute'")
        conn.commit()
    assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 401


async def test_refresh_fails_for_a_deactivated_user(client, owner_dsn) -> None:
    await login(client, "viewer@example.com", PASSWORDS["viewer"])
    with psycopg.connect(owner_dsn) as conn:
        conn.execute("UPDATE app.users SET is_active = false WHERE email = 'viewer@example.com'")
        conn.commit()
    try:
        assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 401
    finally:
        with psycopg.connect(owner_dsn) as conn:
            conn.execute("UPDATE app.users SET is_active = true WHERE email = 'viewer@example.com'")
            conn.commit()


async def test_progressive_backoff_after_repeated_failures(client) -> None:
    for _ in range(3):
        assert (await login(client, ANALYST, "wrong-password-123")).status_code == 401
    blocked = await login(client, ANALYST, PASSWORDS["analyst"])  # even the right password waits
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.json()["type"].endswith("login-backoff")


async def test_successful_login_clears_the_failure_count(client) -> None:
    for _ in range(2):
        await login(client, ANALYST, "wrong-password-123")
    assert (await login(client, ANALYST, PASSWORDS["analyst"])).status_code == 200
    for _ in range(2):
        assert (await login(client, ANALYST, "wrong-password-123")).status_code == 401


async def test_login_rate_limit_per_address(make_client) -> None:
    client = await make_client(login_rate_limit="3/minute")
    statuses = [
        (await login(client, f"user{i}@example.com", "wrong-password-123")).status_code
        for i in range(5)
    ]
    assert statuses == [401, 401, 401, 429, 429]
    limited = await login(client, "user9@example.com", "wrong-password-123")
    assert limited.headers["content-type"].startswith("application/problem+json")
    assert int(limited.headers["retry-after"]) > 0


async def test_audit_trail_records_events_with_hashed_addresses(client, owner_dsn) -> None:
    await login(client, ANALYST, "wrong-password-123")
    await login(client, ANALYST, PASSWORDS["analyst"])
    await client.post("/api/v1/auth/logout", headers=CSRF)
    with psycopg.connect(owner_dsn) as conn:
        rows = conn.execute(
            "SELECT action, ip_hash, detail::text FROM app.audit_log ORDER BY audit_id"
        ).fetchall()
    actions = [r[0] for r in rows]
    assert actions[-3:] == ["login_failed", "login", "logout"]
    for _, ip_hash, detail in rows[-3:]:
        assert ip_hash and len(ip_hash) == 64 and "203.0.113.7" not in ip_hash
        assert ANALYST not in detail


async def test_audit_log_is_append_only(owner_dsn, demo_users) -> None:
    with psycopg.connect(owner_dsn) as conn:
        conn.execute("INSERT INTO app.audit_log (action) VALUES ('test_event')")
        conn.commit()
        for statement in ("UPDATE app.audit_log SET action = 'x'", "DELETE FROM app.audit_log"):
            with pytest.raises(psycopg.errors.RaiseException):
                conn.execute(statement)
            conn.rollback()
    from _common import Settings

    s, data = make_settings(), Settings()
    app_user = psycopg.connect(
        f"postgresql://app_user:{data.app_user_password}@{s.postgres_host}:{s.postgres_port}/{s.postgres_db}"
    )
    with app_user as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("DELETE FROM app.audit_log")
