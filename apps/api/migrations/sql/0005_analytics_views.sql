-- Business-ready views over core. Views are definer views owned by app_owner so that the
-- read-only agent role needs privileges on analytics only. Row Level Security policies on
-- core (Phase 2) apply through these views because the owner is subject to FORCE RLS.

CREATE VIEW analytics.order_items_enriched AS
SELECT
    i.order_id,
    i.order_item_id,
    i.product_id,
    i.seller_id,
    i.price,
    i.freight_value,
    o.status AS order_status,
    o.purchase_ts,
    o.purchase_date,
    date_trunc('month', o.purchase_ts)::date AS purchase_month,
    c.customer_unique_id,
    c.state_code AS customer_state,
    p.category_en AS category,
    s.state_code AS seller_state,
    (o.status NOT IN ('canceled', 'unavailable')) AS is_valid,
    (o.status = 'delivered') AS is_delivered
FROM core.fact_order_items i
JOIN core.fact_orders o ON o.order_id = i.order_id
JOIN core.dim_customer c ON c.customer_id = o.customer_id
JOIN core.dim_product p ON p.product_id = i.product_id
JOIN core.dim_seller s ON s.seller_id = i.seller_id;

CREATE VIEW analytics.orders_enriched AS
WITH item_agg AS (
    SELECT order_id, count(*) AS items, sum(price) AS gmv, sum(freight_value) AS freight
    FROM core.fact_order_items GROUP BY order_id
), pay AS (
    SELECT order_id, sum(payment_value) AS payment_value, max(installments) AS installments
    FROM core.fact_payments GROUP BY order_id
), rev AS (
    SELECT order_id, avg(score)::numeric(4, 2) AS review_score
    FROM core.fact_reviews GROUP BY order_id
), base AS (
    SELECT
        o.order_id,
        o.status AS order_status,
        o.purchase_ts,
        o.purchase_date,
        date_trunc('month', o.purchase_ts)::date AS purchase_month,
        c.customer_unique_id,
        c.state_code AS customer_state,
        (o.status NOT IN ('canceled', 'unavailable')) AS is_valid,
        (o.status = 'delivered') AS is_delivered,
        o.delivered_customer_ts,
        o.delivered_carrier_ts,
        o.estimated_delivery_ts
    FROM core.fact_orders o
    JOIN core.dim_customer c ON c.customer_id = o.customer_id
), ranked AS (
    SELECT order_id,
           row_number() OVER (PARTITION BY customer_unique_id ORDER BY purchase_ts, order_id) AS n
    FROM base WHERE is_valid
)
SELECT
    b.order_id,
    b.order_status,
    b.purchase_ts,
    b.purchase_date,
    b.purchase_month,
    b.customer_unique_id,
    b.customer_state,
    b.is_valid,
    b.is_delivered,
    coalesce(r.n = 1, false) AS is_first_order,
    coalesce(ia.items, 0) AS items,
    coalesce(ia.gmv, 0)::numeric(12, 2) AS gmv,
    coalesce(ia.freight, 0)::numeric(12, 2) AS freight,
    pay.payment_value,
    pay.installments,
    CASE WHEN b.is_delivered AND b.delivered_customer_ts IS NOT NULL
         THEN (extract(epoch FROM b.delivered_customer_ts - b.purchase_ts) / 86400.0)::numeric(10, 2)
    END AS delivery_days,
    CASE WHEN b.is_delivered AND b.delivered_customer_ts IS NOT NULL
         THEN b.delivered_customer_ts::date <= b.estimated_delivery_ts::date
    END AS is_on_time,
    CASE WHEN b.is_delivered AND b.delivered_customer_ts IS NOT NULL
         THEN greatest(0, b.delivered_customer_ts::date - b.estimated_delivery_ts::date)
    END AS late_days,
    CASE WHEN b.delivered_carrier_ts IS NOT NULL
         THEN (extract(epoch FROM b.delivered_carrier_ts - b.purchase_ts) / 86400.0)::numeric(10, 2)
    END AS carrier_handoff_days,
    rev.review_score
FROM base b
LEFT JOIN ranked r ON r.order_id = b.order_id
LEFT JOIN item_agg ia ON ia.order_id = b.order_id
LEFT JOIN pay ON pay.order_id = b.order_id
LEFT JOIN rev ON rev.order_id = b.order_id;

CREATE VIEW analytics.payments_enriched AS
SELECT
    p.order_id,
    p.payment_sequential,
    p.payment_type,
    p.installments,
    p.payment_value,
    o.status AS order_status,
    o.purchase_ts,
    o.purchase_date,
    date_trunc('month', o.purchase_ts)::date AS purchase_month,
    c.state_code AS customer_state,
    (o.status NOT IN ('canceled', 'unavailable')) AS is_valid
FROM core.fact_payments p
JOIN core.fact_orders o ON o.order_id = p.order_id
JOIN core.dim_customer c ON c.customer_id = o.customer_id;

CREATE VIEW analytics.reviews_enriched AS
SELECT
    r.review_key,
    r.review_id,
    r.order_id,
    r.score,
    r.has_text,
    r.created_date,
    date_trunc('month', r.created_ts)::date AS created_month,
    (r.score <= 2) AS is_low_score,
    c.state_code AS customer_state,
    fi.seller_id,
    fi.category,
    ch.chunk_id,
    sen.label AS sentiment,
    t.topic_id,
    t.label_en AS topic_label
FROM core.fact_reviews r
JOIN core.fact_orders o ON o.order_id = r.order_id
JOIN core.dim_customer c ON c.customer_id = o.customer_id
LEFT JOIN LATERAL (
    SELECT i.seller_id, p.category_en AS category
    FROM core.fact_order_items i JOIN core.dim_product p ON p.product_id = i.product_id
    WHERE i.order_id = r.order_id ORDER BY i.order_item_id LIMIT 1
) fi ON true
LEFT JOIN rag.review_chunks ch ON ch.review_key = r.review_key
LEFT JOIN rag.review_sentiment sen ON sen.chunk_id = ch.chunk_id
LEFT JOIN rag.review_topic_assignments ta ON ta.chunk_id = ch.chunk_id
LEFT JOIN rag.review_topics t ON t.topic_id = ta.topic_id;

CREATE VIEW analytics.seller_orders_enriched AS
SELECT
    i.order_id,
    i.seller_id,
    sum(i.price)::numeric(12, 2) AS revenue,
    o.order_status,
    o.purchase_ts,
    o.purchase_date,
    o.purchase_month,
    o.customer_state,
    o.is_valid,
    o.is_delivered,
    o.is_on_time,
    o.delivery_days,
    o.review_score
FROM core.fact_order_items i
JOIN analytics.orders_enriched o ON o.order_id = i.order_id
GROUP BY i.order_id, i.seller_id, o.order_status, o.purchase_ts, o.purchase_date,
         o.purchase_month, o.customer_state, o.is_valid, o.is_delivered, o.is_on_time,
         o.delivery_days, o.review_score;

CREATE VIEW analytics.seller_pareto AS
WITH s AS (
    SELECT seller_id, sum(price) AS revenue
    FROM analytics.order_items_enriched WHERE is_valid GROUP BY seller_id
), r AS (
    SELECT seller_id, revenue,
           row_number() OVER (ORDER BY revenue DESC, seller_id) AS seller_rank,
           count(*) OVER () AS n,
           sum(revenue) OVER (ORDER BY revenue DESC, seller_id ROWS UNBOUNDED PRECEDING)
               / sum(revenue) OVER () AS cumulative_share
    FROM s
)
SELECT seller_id, revenue::numeric(14, 2), seller_rank,
       (seller_rank::numeric / n)::numeric(8, 6) AS seller_rank_pct,
       cumulative_share::numeric(8, 6)
FROM r;

COMMENT ON VIEW analytics.order_items_enriched IS 'One row per order line item with order, customer, product and seller attributes. Valid means the order is not canceled or unavailable.';
COMMENT ON VIEW analytics.orders_enriched IS 'One row per order with item, payment, delivery and review aggregates. Delivery columns are null unless the order was delivered with a recorded delivery date.';
COMMENT ON VIEW analytics.payments_enriched IS 'One row per payment record with order context.';
COMMENT ON VIEW analytics.reviews_enriched IS 'One row per review with the primary item seller and category, sentiment and topic. Seller and category come from the first item of the order.';
COMMENT ON VIEW analytics.seller_orders_enriched IS 'One row per order and seller pair, used for seller level delivery and score metrics.';
COMMENT ON VIEW analytics.seller_pareto IS 'All-time seller revenue ranking with cumulative revenue share, over valid orders.';
