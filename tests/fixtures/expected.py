"""Independent pandas calculations on the synthetic CSV files. They share no code with the
API or the semantic layer, so agreement is evidence that the numbers are right."""

from __future__ import annotations

from pathlib import Path

import pandas as pd


class Expected:
    def __init__(self, directory: Path) -> None:
        read = lambda name, **kw: pd.read_csv(directory / name, **kw)  # noqa: E731
        self.orders = read(
            "olist_orders_dataset.csv",
            parse_dates=[
                "order_purchase_timestamp",
                "order_delivered_customer_date",
                "order_estimated_delivery_date",
            ],
        )
        self.items = read("olist_order_items_dataset.csv")
        self.payments = read("olist_order_payments_dataset.csv")
        self.customers = read("olist_customers_dataset.csv")
        self.products = read("olist_products_dataset.csv")
        self.reviews = read("olist_order_reviews_dataset.csv")
        valid = ~self.orders["order_status"].isin(["canceled", "unavailable"])
        self.valid_ids = set(self.orders.loc[valid, "order_id"])
        self.orders["month"] = self.orders["order_purchase_timestamp"].dt.to_period("M")
        self.valid_items = self.items[self.items["order_id"].isin(self.valid_ids)].merge(
            self.orders[["order_id", "month", "customer_id"]], on="order_id"
        )

    @property
    def gmv(self) -> float:
        return float(self.valid_items["price"].sum())

    @property
    def orders_count(self) -> int:
        return len(self.valid_ids)

    def gmv_by_month(self) -> dict[str, float]:
        grouped = self.valid_items.groupby("month")["price"].sum()
        return {str(k): float(v) for k, v in grouped.items()}

    def gmv_by_seller(self) -> dict[str, float]:
        return {
            k: float(v) for k, v in self.valid_items.groupby("seller_id")["price"].sum().items()
        }

    def status_counts(self) -> dict[str, int]:
        return {k: int(v) for k, v in self.orders["order_status"].value_counts().items()}

    def on_time_rate(self) -> float:
        done = self.orders[
            (self.orders["order_status"] == "delivered")
            & self.orders["order_delivered_customer_date"].notna()
        ]
        on_time = (
            done["order_delivered_customer_date"].dt.normalize()
            <= done["order_estimated_delivery_date"].dt.normalize()
        )
        return float(on_time.mean())

    def unique_customers(self) -> int:
        merged = self.orders[self.orders["order_id"].isin(self.valid_ids)].merge(
            self.customers, on="customer_id"
        )
        return int(merged["customer_unique_id"].nunique())

    def delivered_with_date(self) -> int:
        return int(
            (
                (self.orders["order_status"] == "delivered")
                & self.orders["order_delivered_customer_date"].notna()
            ).sum()
        )

    def written_reviews(self) -> int:
        return int(self.reviews["review_comment_message"].fillna("").str.strip().ne("").sum())
