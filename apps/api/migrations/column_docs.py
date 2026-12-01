"""Column documentation applied with COMMENT ON COLUMN. Texts must not contain quotes."""

from __future__ import annotations

COLUMN_DOCS: dict[str, dict[str, dict[str, str]]] = {
    "order_items_enriched": {
        "columns": {
            "order_id": "Order identifier",
            "order_item_id": "Line number within the order",
            "product_id": "Product identifier",
            "seller_id": "Seller identifier",
            "price": "Item price in BRL, excluding freight",
            "freight_value": "Freight charged for the item in BRL",
            "order_status": "Order status from the source system",
            "purchase_ts": "Purchase timestamp in local Brazil time",
            "purchase_date": "Purchase date in local Brazil time",
            "purchase_month": "First day of the purchase month",
            "customer_unique_id": "Stable customer identifier across orders",
            "customer_state": "Customer state, two letter UF code",
            "category": "Product category in English, unknown when missing",
            "seller_state": "Seller state, two letter UF code",
            "is_valid": "True when the order is not canceled or unavailable",
            "is_delivered": "True when the order status is delivered",
        }
    },
    "orders_enriched": {
        "columns": {
            "order_id": "Order identifier",
            "order_status": "Order status from the source system",
            "purchase_ts": "Purchase timestamp in local Brazil time",
            "purchase_date": "Purchase date in local Brazil time",
            "purchase_month": "First day of the purchase month",
            "customer_unique_id": "Stable customer identifier across orders",
            "customer_state": "Customer state, two letter UF code",
            "is_valid": "True when the order is not canceled or unavailable",
            "is_delivered": "True when the order status is delivered",
            "is_first_order": "True when this is the customer first valid order",
            "items": "Number of line items",
            "gmv": "Sum of item prices in BRL",
            "freight": "Sum of freight values in BRL",
            "payment_value": "Total paid in BRL across payment records",
            "installments": "Highest installment count among payment records",
            "delivery_days": "Days from purchase to customer delivery",
            "is_on_time": "True when delivered on or before the estimated delivery date",
            "late_days": "Whole days delivered after the estimated date, zero when on time",
            "carrier_handoff_days": "Days from purchase to carrier handoff",
            "review_score": "Average review score of the order, 1 to 5",
        }
    },
    "payments_enriched": {
        "columns": {
            "order_id": "Order identifier",
            "payment_sequential": "Payment sequence within the order",
            "payment_type": "Payment method",
            "installments": "Number of installments",
            "payment_value": "Payment amount in BRL",
            "order_status": "Order status from the source system",
            "purchase_ts": "Purchase timestamp in local Brazil time",
            "purchase_date": "Purchase date in local Brazil time",
            "purchase_month": "First day of the purchase month",
            "customer_state": "Customer state, two letter UF code",
            "is_valid": "True when the order is not canceled or unavailable",
        }
    },
    "reviews_enriched": {
        "columns": {
            "review_key": "Surrogate review key",
            "review_id": "Source review identifier",
            "order_id": "Order identifier",
            "score": "Review score from 1 to 5",
            "has_text": "True when the review contains a written comment",
            "created_date": "Review creation date",
            "created_month": "First day of the review creation month",
            "is_low_score": "True when the score is 1 or 2",
            "customer_state": "Customer state, two letter UF code",
            "seller_id": "Seller of the first item in the order",
            "category": "Category of the first item in the order",
            "chunk_id": "Review chunk identifier, null when the review has no text",
            "sentiment": "Offline sentiment label: positive, neutral or negative",
            "topic_id": "Topic cluster identifier",
            "topic_label": "English topic label",
        }
    },
    "seller_orders_enriched": {
        "columns": {
            "order_id": "Order identifier",
            "seller_id": "Seller identifier",
            "revenue": "Item revenue of this seller in the order, BRL",
            "order_status": "Order status from the source system",
            "purchase_ts": "Purchase timestamp in local Brazil time",
            "purchase_date": "Purchase date in local Brazil time",
            "purchase_month": "First day of the purchase month",
            "customer_state": "Customer state, two letter UF code",
            "is_valid": "True when the order is not canceled or unavailable",
            "is_delivered": "True when the order status is delivered",
            "is_on_time": "True when delivered on or before the estimated delivery date",
            "delivery_days": "Days from purchase to customer delivery",
            "review_score": "Average review score of the order, 1 to 5",
        }
    },
    "seller_pareto": {
        "columns": {
            "seller_id": "Seller identifier",
            "revenue": "All-time valid revenue in BRL",
            "seller_rank": "Rank by revenue, 1 is highest",
            "seller_rank_pct": "Rank divided by seller count",
            "cumulative_share": "Share of total revenue held by this and all higher ranked sellers",
        }
    },
}
