"""Test configuration. Database tests need a PostgreSQL instance with pgvector and the roles
created by infra/init/01_init.sh. They run against TEST_POSTGRES_* variables so the real
warehouse is never touched. See `make test-db`."""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "data" / "scripts"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
sys.path.insert(0, str(ROOT / "apps" / "api"))


@pytest.fixture(scope="session")
def synthetic_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from make_synthetic_olist import generate

    target = tmp_path_factory.mktemp("synthetic_olist")
    generate(target)
    return target


@pytest.fixture(scope="session")
def warehouse(synthetic_dir: Path):
    """Migrate a clean test database and load the synthetic dataset into it."""
    from _common import Settings

    overrides = {
        "POSTGRES_HOST": os.environ.get("TEST_POSTGRES_HOST", "localhost"),
        "POSTGRES_PORT": os.environ.get("TEST_POSTGRES_PORT", "5434"),
        "POSTGRES_DB": os.environ.get("TEST_POSTGRES_DB", "marketplace_test"),
    }
    password = os.environ.get("TEST_APP_OWNER_PASSWORD") or Settings().app_owner_password
    if password:
        overrides["APP_OWNER_PASSWORD"] = password
    os.environ.update(overrides)
    env = dict(os.environ)
    api = ROOT / "apps" / "api"
    with contextlib.suppress(subprocess.CalledProcessError):
        subprocess.run(
            [sys.executable, "-m", "alembic", "downgrade", "base"],
            cwd=api,
            env=env,
            check=True,
            capture_output=True,
        )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=api, env=env, check=True
    )
    import load_warehouse

    checks = load_warehouse.load(synthetic_dir)
    return checks
