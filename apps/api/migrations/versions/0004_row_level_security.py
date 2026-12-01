"""row level security for seller scoping"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sql_loader import run_sql  # noqa: E402

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0007_rls.sql")


def downgrade() -> None:
    run_sql("0003_drop.sql")
