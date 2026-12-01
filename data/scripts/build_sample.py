"""Build a stratified 3 percent sample of the Olist data with referential integrity.

Orders are sampled per (purchase month, order status) stratum, at least one per stratum,
with a fixed seed. All dependent rows (items, payments, reviews, customers, sellers,
products) follow the sampled orders. Output uses the original file names and schema in
data/sample/ and is committed to the repository for CI and quick demos.
"""

from __future__ import annotations

import sys

import pandas as pd
from _common import OLIST_FILES, RAW_DIR, SAMPLE_DIR

FRACTION = 0.03
SEED = 42
GEO_ROWS_PER_PREFIX = 5


def main() -> int:
    missing = [n for n in OLIST_FILES if not (RAW_DIR / n).is_file()]
    if missing:
        print("Raw files missing. Run `make data-download` first.")
        return 1
    read = {
        t: pd.read_csv(RAW_DIR / f, dtype=str, keep_default_na=False)
        for f, t in OLIST_FILES.items()
    }
    orders = read["orders"]
    month = orders["order_purchase_timestamp"].str.slice(0, 7)
    sampled = (
        orders.assign(_stratum=month + "|" + orders["order_status"])
        .groupby("_stratum", group_keys=False)
        .apply(lambda g: g.sample(n=max(1, round(len(g) * FRACTION)), random_state=SEED))
        .drop(columns="_stratum")
    )
    ids = set(sampled["order_id"])
    items = read["order_items"][read["order_items"]["order_id"].isin(ids)]
    out = {
        "orders": sampled,
        "order_items": items,
        "order_payments": read["order_payments"][read["order_payments"]["order_id"].isin(ids)],
        "order_reviews": read["order_reviews"][read["order_reviews"]["order_id"].isin(ids)],
        "customers": read["customers"][
            read["customers"]["customer_id"].isin(set(sampled["customer_id"]))
        ],
        "sellers": read["sellers"][read["sellers"]["seller_id"].isin(set(items["seller_id"]))],
        "products": read["products"][read["products"]["product_id"].isin(set(items["product_id"]))],
        "category_translation": read["category_translation"],
    }
    zips = set(out["customers"]["customer_zip_code_prefix"]) | set(
        out["sellers"]["seller_zip_code_prefix"]
    )
    geo = read["geolocation"]
    geo = geo[geo["geolocation_zip_code_prefix"].isin(zips)]
    out["geolocation"] = geo.groupby("geolocation_zip_code_prefix").head(GEO_ROWS_PER_PREFIX)

    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    for file_name, table in OLIST_FILES.items():
        out[table].to_csv(SAMPLE_DIR / file_name, index=False)
        print(f"  {file_name}: {len(out[table]):,} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
