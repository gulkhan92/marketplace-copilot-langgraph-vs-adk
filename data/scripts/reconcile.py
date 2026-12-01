"""Row-count and value reconciliation between raw and core. Used by load_warehouse.py and tests."""

from __future__ import annotations

from dataclasses import dataclass

import psycopg


@dataclass
class Check:
    name: str
    expected: object
    actual: object

    @property
    def ok(self) -> bool:
        return self.expected == self.actual


def scalar(conn: psycopg.Connection, sql: str) -> object:
    row = conn.execute(sql).fetchone()
    return row[0] if row else None


def run_checks(conn: psycopg.Connection) -> list[Check]:
    pairs = {
        "customers": (
            "SELECT count(*) FROM raw.customers",
            "SELECT count(*) FROM core.dim_customer",
        ),
        "sellers": ("SELECT count(*) FROM raw.sellers", "SELECT count(*) FROM core.dim_seller"),
        "products": ("SELECT count(*) FROM raw.products", "SELECT count(*) FROM core.dim_product"),
        "orders": ("SELECT count(*) FROM raw.orders", "SELECT count(*) FROM core.fact_orders"),
        "order_items": (
            "SELECT count(*) FROM raw.order_items",
            "SELECT count(*) FROM core.fact_order_items",
        ),
        "payments": (
            "SELECT count(*) FROM raw.order_payments",
            "SELECT count(*) FROM core.fact_payments",
        ),
        "reviews (distinct review_id, order_id)": (
            "SELECT count(*) FROM (SELECT DISTINCT review_id, order_id FROM raw.order_reviews) d",
            "SELECT count(*) FROM core.fact_reviews",
        ),
        "review chunks (reviews with text)": (
            "SELECT count(*) FROM core.fact_reviews WHERE has_text",
            "SELECT count(*) FROM rag.review_chunks",
        ),
        "sum item price": (
            "SELECT sum(price::numeric) FROM raw.order_items",
            "SELECT sum(price) FROM core.fact_order_items",
        ),
        "sum freight": (
            "SELECT sum(freight_value::numeric) FROM raw.order_items",
            "SELECT sum(freight_value) FROM core.fact_order_items",
        ),
        "sum payment value": (
            "SELECT sum(payment_value::numeric) FROM raw.order_payments",
            "SELECT sum(payment_value) FROM core.fact_payments",
        ),
        "item revenue through analytics view (valid + invalid)": (
            "SELECT sum(price) FROM core.fact_order_items",
            "SELECT sum(price) FROM analytics.order_items_enriched",
        ),
        "orders through analytics view": (
            "SELECT count(*) FROM core.fact_orders",
            "SELECT count(*) FROM analytics.orders_enriched",
        ),
    }
    return [Check(name, scalar(conn, a), scalar(conn, b)) for name, (a, b) in pairs.items()]
