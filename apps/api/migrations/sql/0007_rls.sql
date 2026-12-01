-- Row Level Security. The caller scope travels in two transaction-local settings,
-- app.role and app.seller_id, applied by the API (and by the agent SQL tools) per request.
-- Unset or unknown scope means no rows. The owner role (session_user app_owner) is exempt so
-- that migrations and batch loads keep working. session_user is used instead of current_user
-- because the analytics views run with the privileges of their owner.
CREATE SCHEMA IF NOT EXISTS sec AUTHORIZATION app_owner;
GRANT USAGE ON SCHEMA sec TO app_user, agent_ro;

CREATE FUNCTION sec.scope_role() RETURNS text LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.role', true), '') $$;

CREATE FUNCTION sec.scope_seller() RETURNS text LANGUAGE sql STABLE AS
$$ SELECT CASE WHEN sec.scope_role() = 'seller'
               THEN nullif(current_setting('app.seller_id', true), '') END $$;

CREATE FUNCTION sec.is_unrestricted() RETURNS boolean LANGUAGE sql STABLE AS
$$ SELECT session_user = 'app_owner'
       OR coalesce(sec.scope_role() IN ('admin', 'analyst', 'viewer'), false) $$;

CREATE FUNCTION sec.is_owner() RETURNS boolean LANGUAGE sql STABLE AS
$$ SELECT session_user = 'app_owner' $$;

-- Tables carrying the seller directly.
ALTER TABLE core.fact_order_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.fact_order_items FORCE ROW LEVEL SECURITY;
CREATE POLICY scope_seller ON core.fact_order_items FOR ALL
    USING ((SELECT sec.is_unrestricted()) OR seller_id = (SELECT sec.scope_seller()))
    WITH CHECK ((SELECT sec.is_owner()));

ALTER TABLE core.dim_seller ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.dim_seller FORCE ROW LEVEL SECURITY;
CREATE POLICY scope_seller ON core.dim_seller FOR ALL
    USING ((SELECT sec.is_unrestricted()) OR seller_id = (SELECT sec.scope_seller()))
    WITH CHECK ((SELECT sec.is_owner()));

ALTER TABLE rag.review_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE rag.review_chunks FORCE ROW LEVEL SECURITY;
CREATE POLICY scope_seller ON rag.review_chunks FOR ALL
    USING ((SELECT sec.is_unrestricted()) OR seller_id = (SELECT sec.scope_seller()))
    WITH CHECK ((SELECT sec.is_owner()));

-- Tables reached through the order items of the caller.
ALTER TABLE core.fact_orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.fact_orders FORCE ROW LEVEL SECURITY;
CREATE POLICY scope_seller ON core.fact_orders FOR ALL
    USING ((SELECT sec.is_unrestricted())
           OR EXISTS (SELECT 1 FROM core.fact_order_items i WHERE i.order_id = fact_orders.order_id))
    WITH CHECK ((SELECT sec.is_owner()));

ALTER TABLE core.fact_payments ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.fact_payments FORCE ROW LEVEL SECURITY;
CREATE POLICY scope_seller ON core.fact_payments FOR ALL
    USING ((SELECT sec.is_unrestricted())
           OR EXISTS (SELECT 1 FROM core.fact_order_items i WHERE i.order_id = fact_payments.order_id))
    WITH CHECK ((SELECT sec.is_owner()));

ALTER TABLE core.fact_reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.fact_reviews FORCE ROW LEVEL SECURITY;
CREATE POLICY scope_seller ON core.fact_reviews FOR ALL
    USING ((SELECT sec.is_unrestricted())
           OR EXISTS (SELECT 1 FROM core.fact_order_items i WHERE i.order_id = fact_reviews.order_id))
    WITH CHECK ((SELECT sec.is_owner()));

ALTER TABLE core.dim_customer ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.dim_customer FORCE ROW LEVEL SECURITY;
CREATE POLICY scope_seller ON core.dim_customer FOR ALL
    USING ((SELECT sec.is_unrestricted())
           OR EXISTS (SELECT 1 FROM core.fact_orders o WHERE o.customer_id = dim_customer.customer_id))
    WITH CHECK ((SELECT sec.is_owner()));

ALTER TABLE core.dim_product ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.dim_product FORCE ROW LEVEL SECURITY;
CREATE POLICY scope_seller ON core.dim_product FOR ALL
    USING ((SELECT sec.is_unrestricted())
           OR EXISTS (SELECT 1 FROM core.fact_order_items i WHERE i.product_id = dim_product.product_id))
    WITH CHECK ((SELECT sec.is_owner()));

-- Review enrichment tables follow the visibility of their review chunk.
ALTER TABLE rag.review_sentiment ENABLE ROW LEVEL SECURITY;
ALTER TABLE rag.review_sentiment FORCE ROW LEVEL SECURITY;
CREATE POLICY scope_seller ON rag.review_sentiment FOR ALL
    USING ((SELECT sec.is_unrestricted())
           OR EXISTS (SELECT 1 FROM rag.review_chunks c WHERE c.chunk_id = review_sentiment.chunk_id))
    WITH CHECK ((SELECT sec.is_owner()));

ALTER TABLE rag.review_topic_assignments ENABLE ROW LEVEL SECURITY;
ALTER TABLE rag.review_topic_assignments FORCE ROW LEVEL SECURITY;
CREATE POLICY scope_seller ON rag.review_topic_assignments FOR ALL
    USING ((SELECT sec.is_unrestricted())
           OR EXISTS (SELECT 1 FROM rag.review_chunks c
                      WHERE c.chunk_id = review_topic_assignments.chunk_id))
    WITH CHECK ((SELECT sec.is_owner()));
