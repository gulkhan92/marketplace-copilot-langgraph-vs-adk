"""least privilege grants for the review worker role"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from alembic import op  # noqa: E402
from sql_loader import run_sql  # noqa: E402

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql("0009_agent_reviews_grants.sql")


def downgrade() -> None:
    op.execute(
        "REVOKE SELECT ON rag.review_chunks, rag.review_sentiment, "
        "rag.review_topic_assignments, rag.review_topics FROM agent_reviews"
    )
