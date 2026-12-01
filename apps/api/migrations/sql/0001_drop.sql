-- Drops objects but keeps the schemas, which are created by infra/init/01_init.sh with grants.
DROP TABLE IF EXISTS
    core.fact_reviews, core.fact_payments, core.fact_order_items, core.fact_orders,
    core.dim_product, core.dim_seller, core.dim_customer, core.dim_date, core.dim_state CASCADE;
DROP TABLE IF EXISTS
    raw.customers, raw.geolocation, raw.order_items, raw.order_payments, raw.order_reviews,
    raw.orders, raw.products, raw.sellers, raw.category_translation CASCADE;
