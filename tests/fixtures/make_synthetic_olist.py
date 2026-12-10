"""Generate a small synthetic dataset with the exact Olist CSV schema.

The data is entirely synthetic. It exists to test the loader, the views and the metric
compiler without the licensed dataset. It deliberately includes the awkward cases found in
the real data: a repeated review_id, a null product category, a category missing from the
translation file, canceled and unavailable orders, delivered orders without a delivery date,
orders with several sellers and several payments, and reviews with and without text.
"""

from __future__ import annotations

import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

SEED = 7
STATES = ["SP", "RJ", "MG"]
CATEGORIES = [("beleza_saude", "health_beauty"), ("moveis_decoracao", "furniture_decor"),
              ("esporte_lazer", "sports_leisure"), (None, None), ("categoria_sem_traducao", None)]  # fmt: skip
STATUSES = ["delivered"] * 14 + ["shipped", "canceled", "unavailable", "invoiced", "processing"]
TEXTS = [
    "Produto chegou antes do prazo, muito bom.",
    "A entrega atrasou muito e a embalagem veio danificada.",
    "Nao recebi o produto, pessimo atendimento do vendedor.",
    "Qualidade excelente, recomendo a loja.",
    "Produto diferente da descricao, quero devolver.",
]
N_ORDERS = 400


def write(path: Path, header: list[str], rows: list[list[object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(["" if v is None else v for v in row] for row in rows)


def ts(value: datetime | None) -> str | None:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else None


def generate(
    target: Path,
    n_orders: int = N_ORDERS,
    n_sellers: int = 6,
    n_customers: int = 260,
    n_products: int = 12,
    states: list[str] | None = None,
    extra_categories: int = 0,
) -> None:
    """The defaults reproduce the small test dataset exactly. Larger arguments produce a dataset
    of realistic volume for performance measurements."""
    rng = random.Random(SEED)
    states = states or STATES
    categories = CATEGORIES + [(f"categoria_{i}", f"category_{i}") for i in range(extra_categories)]
    target.mkdir(parents=True, exist_ok=True)

    sellers = [
        [f"s{i:03d}", f"{1000 + i}", "city", states[i % len(states)]] for i in range(n_sellers)
    ]
    products = []
    for i in range(n_products):
        cat = categories[i % len(categories)][0]
        products.append([f"p{i:03d}", cat, 40, 300, 2, 500 + i, 20, 10, 15])
    customers = []
    repeat_cut = n_customers * 200 // 260
    for i in range(n_customers):
        unique = i if i < repeat_cut else i - (n_customers - repeat_cut)
        customers.append(
            [f"c{i:05d}", f"u{unique:05d}", f"{2000 + i}", "city", states[i % len(states)]]
        )

    orders, items, payments, reviews = [], [], [], []
    start = datetime(2017, 1, 5)
    review_n = 0
    for n in range(n_orders):
        oid = f"o{n:05d}"
        purchase = start + timedelta(
            days=rng.randint(0, 580), hours=rng.randint(0, 23), minutes=rng.randint(0, 59)
        )
        status = rng.choice(STATUSES)
        estimated = (purchase + timedelta(days=rng.randint(10, 25))).replace(
            hour=0, minute=0, second=0
        )
        carrier = (
            purchase + timedelta(days=rng.randint(1, 4))
            if status in ("delivered", "shipped")
            else None
        )
        delivered = None
        if status == "delivered" and n % 37 != 0:  # a few delivered orders lack a date
            delivered = purchase + timedelta(days=rng.randint(5, 30))
        orders.append([oid, customers[n % len(customers)][0], status, ts(purchase),
                       ts(purchase + timedelta(hours=2)), ts(carrier), ts(delivered), ts(estimated)])  # fmt: skip
        n_items = rng.choice([1, 1, 1, 2, 3])
        total = 0.0
        for k in range(1, n_items + 1):
            price = round(rng.uniform(10, 400), 2)
            freight = round(rng.uniform(5, 40), 2)
            total += price + freight
            seller = (
                sellers[(n + k) % len(sellers)][0] if n % 5 == 0 else sellers[n % len(sellers)][0]
            )
            items.append(
                [
                    oid,
                    k,
                    products[(n + k) % len(products)][0],
                    seller,
                    ts(purchase + timedelta(days=5)),
                    price,
                    freight,
                ]
            )
        n_pay = 2 if n % 11 == 0 else 1
        for seq in range(1, n_pay + 1):
            payments.append([oid, seq, rng.choice(["credit_card", "boleto", "voucher", "debit_card"]),
                             rng.choice([1, 1, 2, 3, 6, 10]), round(total / n_pay, 2)])  # fmt: skip
        if status not in ("canceled", "unavailable") or n % 2 == 0:
            review_n += 1
            has_text = rng.random() < 0.45
            score = rng.randint(1, 5)
            created = purchase + timedelta(days=rng.randint(8, 35))
            rid = f"r{review_n:05d}" if n != 50 else "r_dup"
            reviews.append([rid, oid, score, "Titulo" if has_text and n % 3 == 0 else None,
                            rng.choice(TEXTS) if has_text else None, ts(created), ts(created + timedelta(days=2))])  # fmt: skip
            if n == 51:  # same review_id on a second order, as in the source data
                reviews.append(["r_dup", oid, 4, None, None, ts(created), ts(created)])

    geolocation = [
        [1000 + i, -23.5 - i / 100, -46.6 - i / 100, "city", STATES[i % 3]] for i in range(6)
    ]
    geolocation += geolocation[:2]  # exact duplicate rows exist in the source
    translation = [[pt, en] for pt, en in categories if pt and en]

    write(
        target / "olist_customers_dataset.csv",
        [
            "customer_id",
            "customer_unique_id",
            "customer_zip_code_prefix",
            "customer_city",
            "customer_state",
        ],
        customers,
    )
    write(
        target / "olist_geolocation_dataset.csv",
        [
            "geolocation_zip_code_prefix",
            "geolocation_lat",
            "geolocation_lng",
            "geolocation_city",
            "geolocation_state",
        ],
        geolocation,
    )
    write(
        target / "olist_order_items_dataset.csv",
        [
            "order_id",
            "order_item_id",
            "product_id",
            "seller_id",
            "shipping_limit_date",
            "price",
            "freight_value",
        ],
        items,
    )
    write(
        target / "olist_order_payments_dataset.csv",
        ["order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"],
        payments,
    )
    write(
        target / "olist_order_reviews_dataset.csv",
        [
            "review_id",
            "order_id",
            "review_score",
            "review_comment_title",
            "review_comment_message",
            "review_creation_date",
            "review_answer_timestamp",
        ],
        reviews,
    )
    write(
        target / "olist_orders_dataset.csv",
        [
            "order_id",
            "customer_id",
            "order_status",
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ],
        orders,
    )
    write(
        target / "olist_products_dataset.csv",
        [
            "product_id",
            "product_category_name",
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_weight_g",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ],
        products,
    )
    write(
        target / "olist_sellers_dataset.csv",
        ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"],
        sellers,
    )
    write(
        target / "product_category_name_translation.csv",
        ["product_category_name", "product_category_name_english"],
        translation,
    )


if __name__ == "__main__":
    import sys

    generate(Path(sys.argv[1]))
