-- The review worker of the agent layer reads review text and its enrichment. It has no access
-- to the warehouse tables, the analytics views or the application schema. Row Level Security
-- applies to it exactly as to any other non-owner role.
GRANT SELECT ON rag.review_chunks, rag.review_sentiment, rag.review_topic_assignments,
    rag.review_topics TO agent_reviews;
GRANT USAGE ON SCHEMA sec TO agent_reviews;
