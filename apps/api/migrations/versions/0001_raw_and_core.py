"""raw and core schemas"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sql_loader import run_sql  # noqa: E402

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0001_raw.sql")
    run_sql("0002_core.sql")


def downgrade() -> None:
    run_sql("0001_drop.sql")
