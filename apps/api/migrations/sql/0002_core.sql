-- Typed star schema. All timestamps are local Brazil time (America/Sao_Paulo) stored
-- without a time zone, exactly as supplied by the source.
CREATE TABLE core.dim_state (
    state_code char(2) PRIMARY KEY,
    ibge_code  smallint NOT NULL UNIQUE,
    state_name text NOT NULL,
    region     text NOT NULL);

CREATE TABLE core.dim_date (
    date_key     date PRIMARY KEY,
    year         smallint NOT NULL,
    quarter      smallint NOT NULL,
    month        smallint NOT NULL,
    month_name   text NOT NULL,
    iso_week     smallint NOT NULL,
    day_of_week  smallint NOT NULL,  -- 1 Monday to 7 Sunday
    is_weekend   boolean NOT NULL,
    is_holiday   boolean NOT NULL,
    holiday_name text);

CREATE TABLE core.dim_customer (
    customer_id        text PRIMARY KEY,
    customer_unique_id text NOT NULL,
    zip_prefix         text,
    city               text,
    state_code         char(2) NOT NULL REFERENCES core.dim_state);
CREATE INDEX ix_dim_customer_unique ON core.dim_customer (customer_unique_id);
CREATE INDEX ix_dim_customer_state ON core.dim_customer (state_code);

CREATE TABLE core.dim_seller (
    seller_id  text PRIMARY KEY,
    zip_prefix text,
    city       text,
    state_code char(2) NOT NULL REFERENCES core.dim_state);
CREATE INDEX ix_dim_seller_state ON core.dim_seller (state_code);

CREATE TABLE core.dim_product (
    product_id         text PRIMARY KEY,
    category_pt        text,
    category_en        text NOT NULL DEFAULT 'unknown',
    name_length        integer,
    description_length integer,
    photos_qty         integer,
    weight_g           integer,
    length_cm          integer,
    height_cm          integer,
    width_cm           integer);
CREATE INDEX ix_dim_product_category ON core.dim_product (category_en);

CREATE TABLE core.fact_orders (
    order_id              text PRIMARY KEY,
    customer_id           text NOT NULL REFERENCES core.dim_customer,
    status                text NOT NULL,
    purchase_ts           timestamp NOT NULL,
    approved_ts           timestamp,
    delivered_carrier_ts  timestamp,
    delivered_customer_ts timestamp,
    estimated_delivery_ts timestamp,
    purchase_date         date GENERATED ALWAYS AS (purchase_ts::date) STORED);
CREATE INDEX ix_fact_orders_date ON core.fact_orders (purchase_date);
CREATE INDEX ix_fact_orders_status ON core.fact_orders (status);
CREATE INDEX ix_fact_orders_customer ON core.fact_orders (customer_id);

CREATE TABLE core.fact_order_items (
    order_id         text NOT NULL REFERENCES core.fact_orders,
    order_item_id    smallint NOT NULL,
    product_id       text NOT NULL REFERENCES core.dim_product,
    seller_id        text NOT NULL REFERENCES core.dim_seller,
    shipping_limit_ts timestamp,
    price            numeric(12, 2) NOT NULL,
    freight_value    numeric(12, 2) NOT NULL,
    PRIMARY KEY (order_id, order_item_id));
CREATE INDEX ix_fact_items_seller ON core.fact_order_items (seller_id);
CREATE INDEX ix_fact_items_product ON core.fact_order_items (product_id);

CREATE TABLE core.fact_payments (
    order_id           text NOT NULL REFERENCES core.fact_orders,
    payment_sequential smallint NOT NULL,
    payment_type       text NOT NULL,
    installments       smallint NOT NULL,
    payment_value      numeric(12, 2) NOT NULL,
    PRIMARY KEY (order_id, payment_sequential));
CREATE INDEX ix_fact_payments_type ON core.fact_payments (payment_type);

CREATE TABLE core.fact_reviews (
    review_key  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    review_id   text NOT NULL,
    order_id    text NOT NULL REFERENCES core.fact_orders,
    score       smallint NOT NULL CHECK (score BETWEEN 1 AND 5),
    title       text,
    message     text,
    created_ts  timestamp,
    answer_ts   timestamp,
    created_date date GENERATED ALWAYS AS (created_ts::date) STORED,
    has_text    boolean GENERATED ALWAYS AS (coalesce(btrim(message), '') <> '') STORED,
    UNIQUE (review_id, order_id));
CREATE INDEX ix_fact_reviews_order ON core.fact_reviews (order_id);
CREATE INDEX ix_fact_reviews_date ON core.fact_reviews (created_date);
