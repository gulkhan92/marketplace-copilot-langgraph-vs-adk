from __future__ import annotations

import pytest
from marketplace_api import seed

pytestmark = pytest.mark.db


def test_seed_refuses_to_run_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setenv("AUDIT_HASH_KEY", "y" * 40)
    with pytest.raises(SystemExit, match="production"):
        seed.main()


def test_seed_requires_strong_passwords(owner_dsn, warehouse) -> None:
    import psycopg

    with psycopg.connect(owner_dsn) as conn, pytest.raises(SystemExit, match="DEMO_ADMIN_PASSWORD"):
        seed.seed(conn, {"DEMO_ADMIN_PASSWORD": "short"})


def test_seed_is_idempotent_and_creates_one_user_per_role(owner_dsn, demo_users) -> None:
    from pathlib import Path

    import psycopg

    environ = {
        "DEMO_ADMIN_PASSWORD": "demo-admin-password-1",
        "DEMO_ANALYST_PASSWORD": "demo-analyst-password-1",
        "DEMO_SELLER_PASSWORD": "demo-seller-password-1",
        "DEMO_VIEWER_PASSWORD": "demo-viewer-password-1",
    }
    with psycopg.connect(owner_dsn) as conn:
        first = seed.seed(conn, environ)
        second = seed.seed(conn, environ)
        roles = conn.execute(
            "SELECT role, count(*) FROM app.users WHERE email LIKE '%@example.com' AND email <> 'seller.b@example.com' GROUP BY role"
        ).fetchall()
    assert first == second and len(first) == 4
    assert dict(roles) == {"admin": 1, "analyst": 1, "seller": 1, "viewer": 1}
    assert Path(seed.SEED_FILE).is_file()
