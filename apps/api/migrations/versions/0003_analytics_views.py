"""analytics views, documentation comments and grants"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from alembic import op  # noqa: E402
from column_docs import COLUMN_DOCS  # noqa: E402
from sql_loader import run_sql  # noqa: E402

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0005_analytics_views.sql")
    for view, doc in COLUMN_DOCS.items():
        for column, text in doc["columns"].items():
            op.execute(f"COMMENT ON COLUMN analytics.{view}.{column} IS '{text}'")
    run_sql("0006_grants.sql")


def downgrade() -> None:
    for view in reversed(list(COLUMN_DOCS)):
        op.execute(f"DROP VIEW IF EXISTS analytics.{view} CASCADE")
