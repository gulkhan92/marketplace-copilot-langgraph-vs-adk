"""rag and app schemas"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sql_loader import run_sql  # noqa: E402

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0003_rag.sql")
    run_sql("0004_app.sql")


def downgrade() -> None:
    run_sql("0002_drop.sql")
