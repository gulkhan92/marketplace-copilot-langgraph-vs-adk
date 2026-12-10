"""Fixtures for API tests. They use the migrated test database from the `warehouse` fixture."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import httpx
import psycopg
import pytest
import pytest_asyncio
from marketplace_api import seed as seed_module
from marketplace_api.config import Settings
from marketplace_api.main import create_app
from marketplace_api.rate_limit import limiter

PASSWORDS = {
    "admin": "demo-admin-password-1",
    "analyst": "demo-analyst-password-1",
    "seller": "demo-seller-password-1",
    "viewer": "demo-viewer-password-1",
}
SELLER_B_PASSWORD = "demo-seller-b-password-1"
CLIENT = ("203.0.113.7", 50000)


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_env": "test",
        "postgres_host": os.environ.get("TEST_POSTGRES_HOST", "localhost"),
        "postgres_port": int(os.environ.get("TEST_POSTGRES_PORT", "5434")),
        "postgres_db": os.environ.get("TEST_POSTGRES_DB", "marketplace_test"),
        "jwt_secret": "test-secret-test-secret-test-secret-0123",
        "audit_hash_key": "test-audit-key-test-audit-key-0123456",
        "cookie_secure": False,
        "login_rate_limit": "1000/minute",
        "cors_origins": ["http://localhost:5173"],
        "db_pool_size": 3,
        "search_embeddings": "off",
        "analytics_cache_ttl_seconds": 60,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


@pytest.fixture(scope="session")
def owner_dsn(warehouse) -> str:
    s = make_settings()
    return (
        f"postgresql://app_owner:{s.app_owner_password}"
        f"@{s.postgres_host}:{s.postgres_port}/{s.postgres_db}"
    )


@pytest.fixture(scope="session")
def agent_dsn(warehouse) -> str:
    s = make_settings()
    from _common import Settings as DataSettings

    return (
        f"postgresql://agent_ro:{DataSettings().agent_ro_password}"
        f"@{s.postgres_host}:{s.postgres_port}/{s.postgres_db}"
    )


@pytest.fixture(scope="session")
def demo_users(owner_dsn: str) -> dict[str, str]:
    """Seeds the four demo users plus a second seller. Returns role -> email and seller ids."""
    seed_file = Path(__file__).resolve().parents[2] / "data" / "seeds" / "users.csv"
    environ = {
        "DEMO_ADMIN_PASSWORD": PASSWORDS["admin"],
        "DEMO_ANALYST_PASSWORD": PASSWORDS["analyst"],
        "DEMO_SELLER_PASSWORD": PASSWORDS["seller"],
        "DEMO_VIEWER_PASSWORD": PASSWORDS["viewer"],
    }
    with psycopg.connect(owner_dsn) as conn:
        seed_module.seed(conn, environ, seed_file)
        own = conn.execute(
            "SELECT seller_id FROM app.users WHERE email = 'seller@example.com'"
        ).fetchone()[0]
        other = conn.execute(
            "SELECT seller_id FROM core.fact_order_items WHERE seller_id <> %s "
            "GROUP BY seller_id ORDER BY sum(price) DESC LIMIT 1",
            (own,),
        ).fetchone()[0]
        from marketplace_api.security.passwords import hash_password

        conn.execute(
            "INSERT INTO app.users (email, display_name, password_hash, role, seller_id) "
            "VALUES ('seller.b@example.com', 'Seller B', %s, 'seller', %s) "
            "ON CONFLICT ((lower(email))) DO UPDATE SET seller_id = EXCLUDED.seller_id, is_active = true",
            (hash_password(SELLER_B_PASSWORD), other),
        )
        conn.commit()
    return {"own_seller": own, "other_seller": other}


@pytest.fixture(autouse=True)
def _reset_limiter() -> None:
    limiter.reset()


@pytest.fixture
def settings() -> Settings:
    return make_settings()


AppFactory = Callable[..., "httpx.AsyncClient"]


@pytest_asyncio.fixture
async def make_client(demo_users) -> AsyncIterator[AppFactory]:
    created: list[tuple[httpx.AsyncClient, object]] = []

    async def factory(**overrides: object) -> httpx.AsyncClient:
        app = create_app(make_settings(**overrides))
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=CLIENT), base_url="http://test"
        )
        created.append((client, app))
        client.app = app  # type: ignore[attr-defined]
        return client

    yield factory
    for client, app in created:
        await client.aclose()
        await app.state.db.dispose()  # type: ignore[attr-defined]


@pytest_asyncio.fixture
async def client(make_client: AppFactory) -> httpx.AsyncClient:
    return await make_client()


CSRF = {"X-CSRF-Protection": "1"}


async def login(client: httpx.AsyncClient, email: str, password: str) -> httpx.Response:
    return await client.post("/api/v1/auth/login", json={"email": email, "password": password})


async def token_for(client: httpx.AsyncClient, role: str) -> str:
    email = {
        "admin": "admin@example.com",
        "analyst": "analyst@example.com",
        "seller": "seller@example.com",
        "viewer": "viewer@example.com",
        "seller_b": "seller.b@example.com",
    }[role]
    password = SELLER_B_PASSWORD if role == "seller_b" else PASSWORDS[role]
    response = await login(client, email, password)
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def get_json(client: httpx.AsyncClient, path: str, token: str, **params: object) -> dict:
    response = await client.get(path, headers=bearer(token), params=params or None)
    assert response.status_code == 200, (path, response.status_code, response.text)
    return response.json()
