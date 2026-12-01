"""Validate the raw Olist files and write data/processed/validation_report.{md,json} (validation_report_sample for the sample).

Checks: file presence, checksums, row counts, null rates, key uniqueness, referential
integrity, date ranges, monthly order volume (sparse period report), review text rate and
duplicate geolocation rows. Row counts are always measured, never assumed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd
from _common import OLIST_FILES, PROCESSED_DIR, RAW_DIR, SAMPLE_DIR
from download_dataset import verify

# A month is "dense" when it holds at least this share of the busiest month's orders.
DENSE_SHARE = 0.10


def load(source: Path = RAW_DIR) -> dict[str, pd.DataFrame]:
    return {
        table: pd.read_csv(source / name, dtype=str, keep_default_na=True)
        for name, table in OLIST_FILES.items()
    }


def null_rates(frames: dict[str, pd.DataFrame]) -> dict[str, dict[str, float]]:
    return {
        t: {c: round(float(v), 4) for c, v in df.isna().mean().items()} for t, df in frames.items()
    }


def key_uniqueness(frames: dict[str, pd.DataFrame]) -> dict[str, dict[str, Any]]:
    keys = {
        "customers": ["customer_id"],
        "orders": ["order_id"],
        "order_items": ["order_id", "order_item_id"],
        "order_payments": ["order_id", "payment_sequential"],
        "order_reviews": ["review_id", "order_id"],
        "products": ["product_id"],
        "sellers": ["seller_id"],
        "category_translation": ["product_category_name"],
    }
    out: dict[str, dict[str, Any]] = {}
    for table, cols in keys.items():
        duplicates = int(frames[table].duplicated(subset=cols).sum())
        out[table] = {"key": cols, "duplicate_rows": duplicates}
    reviews = frames["order_reviews"]
    out["order_reviews"]["duplicate_review_id_values"] = int(
        reviews["review_id"].duplicated().sum()
    )
    out["order_reviews"]["orders_with_multiple_reviews"] = int(
        (reviews.groupby("order_id").size() > 1).sum()
    )
    return out


def referential_integrity(frames: dict[str, pd.DataFrame]) -> dict[str, int]:
    def orphans(child: str, col: str, parent: str, pcol: str) -> int:
        return int((~frames[child][col].dropna().isin(frames[parent][pcol])).sum())

    return {
        "orders.customer_id -> customers": orphans("orders", "customer_id", "customers", "customer_id"),
        "order_items.order_id -> orders": orphans("order_items", "order_id", "orders", "order_id"),
        "order_items.product_id -> products": orphans("order_items", "product_id", "products", "product_id"),
        "order_items.seller_id -> sellers": orphans("order_items", "seller_id", "sellers", "seller_id"),
        "order_payments.order_id -> orders": orphans("order_payments", "order_id", "orders", "order_id"),
        "order_reviews.order_id -> orders": orphans("order_reviews", "order_id", "orders", "order_id"),
    }  # fmt: skip


def date_ranges(frames: dict[str, pd.DataFrame]) -> dict[str, dict[str, str]]:
    spec = {
        "orders": ["order_purchase_timestamp", "order_delivered_customer_date", "order_estimated_delivery_date"],
        "order_reviews": ["review_creation_date"],
        "order_items": ["shipping_limit_date"],
    }  # fmt: skip
    out: dict[str, dict[str, str]] = {}
    for table, cols in spec.items():
        for col in cols:
            series = pd.to_datetime(frames[table][col], errors="coerce").dropna()
            out[f"{table}.{col}"] = {"min": str(series.min()), "max": str(series.max())}
    return out


def monthly_volume(frames: dict[str, pd.DataFrame]) -> dict[str, Any]:
    purchase = pd.to_datetime(frames["orders"]["order_purchase_timestamp"], errors="coerce")
    counts = purchase.dt.to_period("M").value_counts().sort_index()
    threshold = DENSE_SHARE * counts.max()
    dense = counts[counts >= threshold]
    return {
        "orders_per_month": {str(k): int(v) for k, v in counts.items()},
        "sparse_months": [str(k) for k, v in counts.items() if v < threshold],
        "dense_window": {"start": str(dense.index.min()), "end": str(dense.index.max())},
        "dense_rule": f"months with at least {int(DENSE_SHARE * 100)} percent of the busiest month",
    }


def review_text(frames: dict[str, pd.DataFrame]) -> dict[str, float | int]:
    reviews = frames["order_reviews"]
    has_text = reviews["review_comment_message"].fillna("").str.strip().ne("")
    return {
        "reviews": len(reviews),
        "with_text": int(has_text.sum()),
        "text_rate": round(float(has_text.mean()), 4),
    }


def geolocation(frames: dict[str, pd.DataFrame]) -> dict[str, int]:
    geo = frames["geolocation"]
    return {
        "rows": len(geo),
        "exact_duplicate_rows": int(geo.duplicated().sum()),
        "distinct_zip_prefixes": int(geo["geolocation_zip_code_prefix"].nunique()),
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = ["# Dataset validation report", ""]
    lines += ["## Row counts", "", "| Table | Rows |", "|---|---|"]
    lines += [f"| {t} | {n:,} |" for t, n in report["row_counts"].items()]
    lines += ["", "## Key uniqueness", "", "| Table | Key | Duplicate rows |", "|---|---|---|"]
    for table, info in report["key_uniqueness"].items():
        lines.append(f"| {table} | {', '.join(info['key'])} | {info['duplicate_rows']:,} |")
    extra = report["key_uniqueness"]["order_reviews"]
    lines += [
        "",
        f"Reviews: {extra['duplicate_review_id_values']:,} repeated review_id values, "
        f"{extra['orders_with_multiple_reviews']:,} orders with more than one review.",
        "",
        "## Referential integrity (orphan rows)",
        "",
    ]
    lines += [f"- {rule}: {n:,}" for rule, n in report["referential_integrity"].items()]
    lines += ["", "## Date ranges", ""]
    lines += [f"- {k}: {v['min']} to {v['max']}" for k, v in report["date_ranges"].items()]
    mv = report["monthly_volume"]
    lines += [
        "",
        "## Monthly order volume",
        "",
        f"Dense window ({mv['dense_rule']}): {mv['dense_window']['start']} to {mv['dense_window']['end']}.",
        f"Sparse months: {', '.join(mv['sparse_months']) or 'none'}.",
        "",
        "| Month | Orders |",
        "|---|---|",
    ]
    lines += [f"| {m} | {n:,} |" for m, n in mv["orders_per_month"].items()]
    rt = report["review_text"]
    lines += [
        "",
        "## Reviews",
        "",
        f"{rt['with_text']:,} of {rt['reviews']:,} reviews contain text ({rt['text_rate']:.1%}).",
        "",
        "## Geolocation",
        "",
        f"{report['geolocation']['rows']:,} rows, {report['geolocation']['exact_duplicate_rows']:,} "
        f"exact duplicate rows, {report['geolocation']['distinct_zip_prefixes']:,} distinct zip prefixes.",
        "",
        "## Null rates above 1 percent",
        "",
    ]
    for table, cols in report["null_rates"].items():
        for col, rate in cols.items():
            if rate > 0.01:
                lines.append(f"- {table}.{col}: {rate:.1%}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["raw", "sample"], default="raw")
    args = parser.parse_args()
    source = SAMPLE_DIR if args.source == "sample" else RAW_DIR
    if args.source == "raw":
        print("Checking files and checksums")
        if not verify():
            return 1
    frames = load(source)
    report: dict[str, Any] = {
        "row_counts": {t: len(df) for t, df in frames.items()},
        "null_rates": null_rates(frames),
        "key_uniqueness": key_uniqueness(frames),
        "referential_integrity": referential_integrity(frames),
        "date_ranges": date_ranges(frames),
        "monthly_volume": monthly_volume(frames),
        "review_text": review_text(frames),
        "geolocation": geolocation(frames),
    }
    suffix = "" if args.source == "raw" else "_sample"
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    (PROCESSED_DIR / f"validation_report{suffix}.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    (PROCESSED_DIR / f"validation_report{suffix}.md").write_text(
        render_markdown(report), encoding="utf-8"
    )
    orphan_total = sum(report["referential_integrity"].values())
    print(f"Report written to data/processed/. Orphan rows: {orphan_total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
