CREATE TABLE rag.review_chunks (
    chunk_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    review_key bigint NOT NULL UNIQUE REFERENCES core.fact_reviews,
    text       text NOT NULL,
    language   text NOT NULL DEFAULT 'pt',
    order_id   text NOT NULL,
    seller_id  text,          -- seller of the first item of the order (see docs/DATASET.md)
    state      char(2),       -- customer state
    category   text,          -- category of the first item of the order
    score      smallint NOT NULL,
    created_at timestamp,
    embedding  vector(1024),
    tsv        tsvector GENERATED ALWAYS AS (to_tsvector('portuguese', text)) STORED);
CREATE INDEX ix_chunks_seller ON rag.review_chunks (seller_id);
CREATE INDEX ix_chunks_state ON rag.review_chunks (state);
CREATE INDEX ix_chunks_category ON rag.review_chunks (category);
CREATE INDEX ix_chunks_created ON rag.review_chunks (created_at);
-- GIN (full text) and HNSW (vector) indexes are built after embedding by embed_reviews.py.

CREATE TABLE rag.review_topics (
    topic_id       smallint PRIMARY KEY,
    keywords       text[] NOT NULL,
    label_en       text,
    label_reviewed boolean NOT NULL DEFAULT false,
    size           integer NOT NULL);

CREATE TABLE rag.review_topic_assignments (
    chunk_id bigint PRIMARY KEY REFERENCES rag.review_chunks ON DELETE CASCADE,
    topic_id smallint NOT NULL REFERENCES rag.review_topics);
CREATE INDEX ix_topic_assign_topic ON rag.review_topic_assignments (topic_id);

CREATE TABLE rag.review_sentiment (
    chunk_id bigint PRIMARY KEY REFERENCES rag.review_chunks ON DELETE CASCADE,
    label    text NOT NULL CHECK (label IN ('positive', 'neutral', 'negative')),
    score    real NOT NULL,
    model    text NOT NULL);

CREATE TABLE rag.sql_examples (
    example_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    question   text NOT NULL,
    spec       jsonb NOT NULL,
    sql        text NOT NULL,
    embedding  vector(1024));

CREATE TABLE rag.intent_examples (
    example_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    utterance  text NOT NULL,
    intent     text NOT NULL,
    language   text NOT NULL,
    embedding  vector(1024));
