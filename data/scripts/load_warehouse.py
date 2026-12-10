"""Load the raw CSV files into PostgreSQL and transform them into the core schema.

Steps: load raw (text), build dim_state and dim_date, transform into core with explicit
types, create review chunks, refresh statistics, then run reconciliation checks.
The load is idempotent. It replaces raw and core content and the review chunks, and
therefore also removes embeddings, sentiment and topics (re-run `make data-nlp`).
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import date, timedelta
from pathlib import Path

import holidays
import psycopg
from _common import DATA_DIR, OLIST_FILES, RAW_DIR, SAMPLE_DIR, connect
from reconcile import Check, run_checks

CORE_TABLES = [
    "core.fact_reviews", "core.fact_payments", "core.fact_order_items", "core.fact_orders",
    "core.dim_product", "core.dim_seller", "core.dim_customer", "core.dim_date", "core.dim_state",
]  # fmt: skip

DATE_START = date(2016, 1, 1)
DATE_END = date(2019, 12, 31)


def load_raw(conn: psycopg.Connection, source: Path) -> None:
    for file_name, table in OLIST_FILES.items():
        path = source / file_name
        conn.execute(f"TRUNCATE raw.{table}")
        copy_sql = f"COPY raw.{table} FROM STDIN WITH (FORMAT csv, HEADER true)"
        with path.open("rb") as handle, conn.cursor() as cur, cur.copy(copy_sql) as copy:
            while block := handle.read(1 << 20):
                copy.write(block)
        count = conn.execute(f"SELECT count(*) FROM raw.{table}").fetchone()
        print(f"  raw.{table}: {count[0] if count else 0:,} rows")


def load_states(conn: psycopg.Connection) -> None:
    with (DATA_DIR / "reference" / "br_state_codes.csv").open(encoding="utf-8") as handle:
        rows = [
            (r["uf"], int(r["ibge_code"]), r["state_name"], r["region"])
            for r in csv.DictReader(handle)
        ]
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO core.dim_state (state_code, ibge_code, state_name, region) "
            "VALUES (%s, %s, %s, %s)",
            rows,
        )


def black_friday(year: int) -> date:
    """Friday after the fourth Thursday of November."""
    first = date(year, 11, 1)
    first_thursday = first + timedelta(days=(3 - first.weekday()) % 7)
    return first_thursday + timedelta(days=22)


def load_dates(conn: psycopg.Connection) -> None:
    br = holidays.country_holidays("BR", years=range(DATE_START.year, DATE_END.year + 1))
    special = {black_friday(y): "Black Friday" for y in range(DATE_START.year, DATE_END.year + 1)}
    rows = []
    day = DATE_START
    while day <= DATE_END:
        name = br.get(day) or special.get(day)
        iso = day.isocalendar()
        rows.append((
            day, day.year, (day.month - 1) // 3 + 1, day.month, day.strftime("%B"),
            iso.week, iso.weekday, iso.weekday >= 6, name is not None, name,
        ))  # fmt: skip
        day += timedelta(days=1)
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO core.dim_date VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", rows
        )


TRANSFORMS = [
    """INSERT INTO core.dim_customer
       SELECT customer_id, customer_unique_id, customer_zip_code_prefix, customer_city,
              upper(customer_state)
       FROM raw.customers""",
    """INSERT INTO core.dim_seller
       SELECT seller_id, seller_zip_code_prefix, seller_city, upper(seller_state)
       FROM raw.sellers""",
    # Categories missing from the translation file keep their Portuguese name. Null
    # categories become 'unknown'.
    """INSERT INTO core.dim_product
       SELECT p.product_id,
              p.product_category_name,
              coalesce(t.product_category_name_english, p.product_category_name, 'unknown'),
              nullif(p.product_name_lenght, '')::numeric::integer,
              nullif(p.product_description_lenght, '')::numeric::integer,
              nullif(p.product_photos_qty, '')::numeric::integer,
              nullif(p.product_weight_g, '')::numeric::integer,
              nullif(p.product_length_cm, '')::numeric::integer,
              nullif(p.product_height_cm, '')::numeric::integer,
              nullif(p.product_width_cm, '')::numeric::integer
       FROM raw.products p
       LEFT JOIN raw.category_translation t
              ON t.product_category_name = p.product_category_name""",
    """INSERT INTO core.fact_orders
       (order_id, customer_id, status, purchase_ts, approved_ts, delivered_carrier_ts,
        delivered_customer_ts, estimated_delivery_ts)
       SELECT order_id, customer_id, lower(order_status),
              order_purchase_timestamp::timestamp,
              nullif(order_approved_at, '')::timestamp,
              nullif(order_delivered_carrier_date, '')::timestamp,
              nullif(order_delivered_customer_date, '')::timestamp,
              nullif(order_estimated_delivery_date, '')::timestamp
       FROM raw.orders""",
    """INSERT INTO core.fact_order_items
       SELECT order_id, order_item_id::smallint, product_id, seller_id,
              nullif(shipping_limit_date, '')::timestamp, price::numeric, freight_value::numeric
       FROM raw.order_items""",
    """INSERT INTO core.fact_payments
       SELECT order_id, payment_sequential::smallint, payment_type,
              payment_installments::smallint, payment_value::numeric
       FROM raw.order_payments""",
    # review_id repeats across orders in the source; (review_id, order_id) is the grain.
    """INSERT INTO core.fact_reviews
       (review_id, order_id, score, title, message, created_ts, answer_ts)
       SELECT DISTINCT ON (review_id, order_id)
              review_id, order_id, review_score::smallint,
              nullif(btrim(review_comment_title), ''),
              nullif(btrim(review_comment_message), ''),
              nullif(review_creation_date, '')::timestamp,
              nullif(review_answer_timestamp, '')::timestamp
       FROM raw.order_reviews
       ORDER BY review_id, order_id, review_answer_timestamp DESC NULLS LAST""",
    # One chunk per written review. Seller and category come from the first item of the order.
    """INSERT INTO rag.review_chunks
       (review_key, text, order_id, seller_id, state, category, score, created_at)
       SELECT r.review_key,
              CASE WHEN r.title IS NULL THEN r.message ELSE r.title || '. ' || r.message END,
              r.order_id, fi.seller_id, c.state_code, fi.category, r.score, r.created_ts
       FROM core.fact_reviews r
       JOIN core.fact_orders o ON o.order_id = r.order_id
       JOIN core.dim_customer c ON c.customer_id = o.customer_id
       LEFT JOIN LATERAL (
           SELECT i.seller_id, p.category_en AS category
           FROM core.fact_order_items i JOIN core.dim_product p ON p.product_id = i.product_id
           WHERE i.order_id = r.order_id ORDER BY i.order_item_id LIMIT 1) fi ON true
       WHERE r.has_text""",
]


def load(source: Path) -> list[Check]:
    """Replace raw, core and review chunks from CSV files in `source`. Returns the checks."""
    with connect() as conn:
        print(f"Loading raw tables from {source}")
        load_raw(conn, source)
        print("Rebuilding core")
        conn.execute("TRUNCATE rag.review_chunks, " + ", ".join(CORE_TABLES) + " CASCADE")
        load_states(conn)
        load_dates(conn)
        for statement in TRANSFORMS:
            conn.execute(statement)
        conn.commit()
        # The unscoped copy of the analytics views is materialized and must follow the data.
        conn.execute("SELECT sec.refresh_analytics()")
        conn.commit()
        for schema in ("raw", "core", "rag"):
            tables = conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = %s", (schema,)
            ).fetchall()
            for (table,) in tables:
                conn.execute(f"ANALYZE {schema}.{table}")
        return run_checks(conn)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["raw", "sample"], default="raw")
    parser.add_argument("--dir", type=Path, help="explicit CSV directory (overrides --source)")
    args = parser.parse_args()
    source = args.dir or (SAMPLE_DIR if args.source == "sample" else RAW_DIR)
    missing = [n for n in OLIST_FILES if not (source / n).is_file()]
    if missing:
        print(f"Missing files in {source}: " + ", ".join(missing))
        if source == RAW_DIR:
            print("Run `make data-download` first.")
        return 1
    checks = load(source)
    print("Reconciliation")
    for check in checks:
        print(
            f"  {'ok  ' if check.ok else 'FAIL'} {check.name}: {check.expected} vs {check.actual}"
        )
    return 0 if all(c.ok for c in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
