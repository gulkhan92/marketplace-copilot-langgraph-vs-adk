"""Creates one demo user per role. Demo only: passwords come from environment variables and the
script refuses to run when APP_ENV=production. Runs as the app_owner role.

Usage: python -m marketplace_api.seed
"""

from __future__ import annotations

import csv
import os
import sys
from pathlib import Path

import psycopg

from .config import REPO_ROOT, Settings
from .security.passwords import hash_password

SEED_FILE = REPO_ROOT / "data" / "seeds" / "users.csv"
PASSWORD_VARIABLES = {
    "admin": "DEMO_ADMIN_PASSWORD",
    "analyst": "DEMO_ANALYST_PASSWORD",
    "seller": "DEMO_SELLER_PASSWORD",
    "viewer": "DEMO_VIEWER_PASSWORD",
}


def seller_by_rank(conn: psycopg.Connection, rank: int) -> str:
    """Seller with the given revenue rank (1 is the largest). Falls back to the smallest."""
    rows = conn.execute(
        "SELECT seller_id FROM core.fact_order_items GROUP BY seller_id "
        "ORDER BY sum(price) DESC, seller_id"
    ).fetchall()
    if not rows:
        raise SystemExit("No sellers in the warehouse. Run `make data-load` first.")
    return rows[min(rank, len(rows)) - 1][0]


def seed(
    conn: psycopg.Connection, environ: dict[str, str], seed_file: Path = SEED_FILE
) -> list[str]:
    created: list[str] = []
    with seed_file.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            variable = PASSWORD_VARIABLES[row["role"]]
            password = environ.get(variable, "")
            if len(password) < 12:
                raise SystemExit(f"{variable} must be set to at least 12 characters")
            seller_id = (
                seller_by_rank(conn, int(row["seller_rank"])) if row["seller_rank"] else None
            )
            conn.execute(
                "INSERT INTO app.users (email, display_name, password_hash, role, seller_id) "
                "VALUES (lower(%s), %s, %s, %s, %s) "
                "ON CONFLICT ((lower(email))) DO UPDATE SET display_name = EXCLUDED.display_name, "
                "password_hash = EXCLUDED.password_hash, role = EXCLUDED.role, "
                "seller_id = EXCLUDED.seller_id, is_active = true",
                (
                    row["email"],
                    row["display_name"],
                    hash_password(password),
                    row["role"],
                    seller_id,
                ),
            )
            created.append(f"{row['email']} ({row['role']})")
    conn.commit()
    return created


def main() -> None:
    settings = Settings()
    if settings.is_production:
        raise SystemExit("Refusing to seed demo users when APP_ENV=production")
    dsn = (
        f"postgresql://app_owner:{settings.app_owner_password}"
        f"@{settings.postgres_host}:{settings.postgres_port}/{settings.postgres_db}"
    )
    environ = {k: v for k, v in os.environ.items()}
    env_file = REPO_ROOT / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.startswith("#"):
                key, _, value = line.partition("=")
                environ.setdefault(key.strip(), value.strip())
    with psycopg.connect(dsn) as conn:
        for item in seed(conn, environ):
            print(f"Seeded {item}")
    print(
        "Demo accounts only. Never use these credentials outside a local environment.",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
