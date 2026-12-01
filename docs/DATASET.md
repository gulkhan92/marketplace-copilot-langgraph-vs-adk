# Dataset and warehouse

This document describes how the data is acquired, validated and modeled. The data card in `data/README.md` summarizes sources and caveats.

## Acquisition

Option A (scripted):

1. Create a free Kaggle account and generate an API token under Account settings, API, Create New Token.
2. Save the token as `~/.kaggle/access_token` (new format) or `~/.kaggle/kaggle.json` (legacy format) and run `chmod 600` on it.
3. Run `make data-download`. The script downloads `olistbr/brazilian-ecommerce` into `data/raw/olist/` and verifies SHA-256 checksums against `data/checksums.sha256`. The checksum file is generated on the first successful download and should then be committed.

Option B (manual): download the zip from the Kaggle dataset page, unzip it into `data/raw/olist/` and run `make data-verify`.

The scripts are idempotent and never write credentials into the repository.

## Validation

`make data-validate` writes `data/processed/validation_report.md` and `.json` with file presence, checksums, row counts, null rates, key uniqueness, referential integrity, date ranges, monthly order volume, review text rate and duplicate geolocation rows. A month is classified as dense when it holds at least 10 percent of the orders of the busiest month. Dashboards default to the dense window.

## Warehouse layers

| Schema | Purpose |
|---|---|
| `raw` | One table per CSV file, every column as text. |
| `core` | Typed star schema: `dim_customer`, `dim_seller`, `dim_product`, `dim_date`, `dim_state`, `fact_orders`, `fact_order_items`, `fact_payments`, `fact_reviews`. |
| `analytics` | Views with business-ready columns, documented with `COMMENT ON`. |
| `rag` | Review chunks with embeddings and full-text vectors, topics, sentiment, and the few-shot example tables. |
| `app` | Users, roles, tokens, audit log, conversations, runs, benchmarks. |
| `lg`, `adk` | Reserved for the persistence tables of each agent framework. |

Modeling decisions:

- Timestamps are local Brazil time (America/Sao_Paulo) stored without a time zone, exactly as supplied.
- Product categories are translated to English with the translation file. Categories missing from the translation keep their Portuguese name. Null categories become `unknown`.
- A valid order is one whose status is not `canceled` or `unavailable`.
- On-time delivery compares calendar dates: delivered on or before the estimated date.
- `analytics` views are definer views owned by the schema owner so that the read-only agent role needs privileges on `analytics` only. Row Level Security policies (Phase 2) apply through the views.
- Indexes: HNSW (`vector_cosine_ops`, m 16, ef_construction 64) and GIN on `rag.review_chunks`, created by `make data-embed` after the vectors exist. B-tree indexes on date, seller, state, category and status.

## Semantic layer

`data/semantic/metrics.yaml` and `dimensions.yaml` define every metric and dimension. `agent_core.semantic.SemanticLayer` validates the files and compiles a `MetricQuerySpec` into parameterized SQL. Each metric lists one expression per source relation. The compiler picks the first source that supports all requested metrics, dimensions and filters, and raises an error when no single source does. Identifiers and expressions come only from the YAML files. Values are always bound parameters.

## NLP assets

- Chunks: one per written review, title and message joined. Embedded with BAAI/bge-m3 (1024 dimensions).
- Sentiment: offline multilingual model, results in `rag.review_sentiment`, agreement with star rating in `data/processed/sentiment_agreement.md`.
- Topics: MiniBatchKMeans with 20 clusters over embeddings, c-TF-IDF keywords, English labels drafted by the local model and reviewed by a person.

## Evaluation sets

`make data-eval` generates `golden_questions.jsonl` (150 questions), `sql_examples.jsonl` and `intent_examples.jsonl`. Expected values are computed from the warehouse through the semantic layer. Every item carries `reviewed: false` until a person has checked the question, the route and the numbers. Split: 30 percent dev, 70 percent test, per category. Retrieval examples are built from the dev split only, and intent examples are checked for overlap with the golden set.

## Testing

Unit tests need no database. Database tests (`make test-db`) run against a separate test database that is loaded with a synthetic dataset in the Olist schema (`tests/fixtures/make_synthetic_olist.py`). They check reconciliation, a revenue and monthly order cross-check against an independent pandas calculation, that every metric executes, handling of source data quirks, documentation of every view column, and that the read-only agent role can read `analytics` but not `core`.
