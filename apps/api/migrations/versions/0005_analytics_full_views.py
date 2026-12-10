"""materialized copy of the analytics views for roles that read every row"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from alembic import op  # noqa: E402
from sql_loader import SQL_DIR  # noqa: E402

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# Dependency order: later entries read earlier ones.
VIEWS = [
    "order_items_enriched",
    "orders_enriched",
    "payments_enriched",
    "reviews_enriched",
    "seller_orders_enriched",
    "seller_pareto",
]
INDEXES = [
    "CREATE INDEX ON analytics_full.order_items_enriched (purchase_date)",
    "CREATE INDEX ON analytics_full.order_items_enriched (seller_id)",
    "CREATE INDEX ON analytics_full.order_items_enriched (category)",
    "CREATE INDEX ON analytics_full.order_items_enriched (customer_state)",
    "CREATE INDEX ON analytics_full.orders_enriched (purchase_date)",
    "CREATE INDEX ON analytics_full.orders_enriched (customer_state)",
    "CREATE INDEX ON analytics_full.orders_enriched (order_id)",
    "CREATE INDEX ON analytics_full.payments_enriched (purchase_date)",
    "CREATE INDEX ON analytics_full.reviews_enriched (created_date)",
    "CREATE INDEX ON analytics_full.reviews_enriched (seller_id)",
    "CREATE INDEX ON analytics_full.seller_orders_enriched (purchase_date)",
    "CREATE INDEX ON analytics_full.seller_orders_enriched (seller_id)",
]


def definitions() -> str:
    """The view definitions as materialized views in analytics_full, without comments."""
    sql = (SQL_DIR / "0005_analytics_views.sql").read_text(encoding="utf-8")
    sql = "\n".join(line for line in sql.splitlines() if not line.startswith("COMMENT ON"))
    sql = sql.replace("CREATE VIEW analytics.", "CREATE MATERIALIZED VIEW analytics_full.")
    sql = sql.replace("analytics.", "analytics_full.")
    # Each statement ends with a semicolon at the end of a line; add WITH DATA before it.
    return re.sub(r";\s*$", " WITH DATA;", sql, flags=re.MULTILINE)


def upgrade() -> None:
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA core, rag TO analytics_reader")
    op.execute("SET LOCAL ROLE analytics_reader")
    raw = op.get_bind().connection.dbapi_connection
    raw.execute(definitions())
    for statement in INDEXES:
        op.execute(statement)
    op.execute("RESET ROLE")
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA analytics_full TO app_full")
    refresh = "\n".join(
        f"    REFRESH MATERIALIZED VIEW analytics_full.{view};" for view in VIEWS
    )
    op.execute(
        "CREATE FUNCTION sec.refresh_analytics() RETURNS void LANGUAGE plpgsql AS $$\n"
        f"BEGIN\n{refresh}\nEND $$"
    )
    op.execute("REVOKE EXECUTE ON FUNCTION sec.refresh_analytics() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION sec.refresh_analytics() TO app_owner")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS sec.refresh_analytics()")
    for view in reversed(VIEWS):
        op.execute(f"DROP MATERIALIZED VIEW IF EXISTS analytics_full.{view} CASCADE")
