# Data card

## Contents

| Path | Tracked | Description |
|---|---|---|
| `raw/olist/` | no | Nine original CSV files from Kaggle. |
| `sample/` | yes | Stratified 3 percent sample in the same CSV schema. Used by CI and quick demo mode. |
| `reference/` | yes | `br_state_codes.csv` and `br_states.geojson` (IBGE). |
| `semantic/` | yes | `metrics.yaml` and `dimensions.yaml`, the single source of truth for metric definitions. |
| `eval/` | yes | Golden questions, SQL examples, intent examples and injection probes. |
| `seeds/` | yes | Demo users and roles. Passwords come from the environment at seed time. |
| `processed/` | no | Validation reports, sentiment agreement report. |
| `scripts/` | yes | Acquisition, validation, loading and NLP scripts. |

License and attribution: see `LICENSE-DATA.md`. The dataset is licensed CC BY-NC-SA 4.0 (non-commercial).

## Source dataset

Olist Brazilian E-Commerce Public Dataset, roughly September 2016 to October 2018. It covers orders, line items, payments, delivery timestamps, sellers, products, customers, geography and reviews with free text in Portuguese.

Row counts are never assumed. Run `make data-validate` to produce `processed/validation_report.md`, which lists measured row counts, null rates, key uniqueness, referential integrity, date ranges and monthly order volume.

## Rebuild

```
make data-download      # needs Kaggle credentials, see docs/DATASET.md
make data-verify        # checksums
make data-validate      # validation report
make data-reference     # IBGE GeoJSON
make db-up db-migrate
make data-load          # raw -> core -> analytics, with reconciliation
make data-nlp           # embeddings, sentiment, topics (long running)
make data-eval          # golden questions and example sets
```

`make data-load SOURCE=sample` loads the committed sample instead of the full files.

## Schema layers

`raw` holds the untouched CSV content as text. `core` is a typed star schema. `analytics` holds business-ready views. `rag` holds review chunks, embeddings, topics, sentiment and few-shot example tables. `app` holds application tables. See `docs/DATASET.md`.

## Known caveats

- Volume is sparse in late 2016 and in the last months of 2018. Dashboards default to the dense window reported by the validation script.
- `review_id` is not unique in the source. The grain of `core.fact_reviews` is `(review_id, order_id)`.
- Reviews are attributed to the seller and category of the first item of the order. For orders with several sellers this is an approximation.
- The source contains no commission data. Estimated commission revenue is an assumption with a configurable rate.
- Written reviews are in Portuguese. Roughly four in ten reviews contain text, the exact rate is reported by the validation script.
- Customers rarely order twice. The low repeat rate is a property of the data.

## NLP asset quality

Sentiment agreement with the star rating is reported in `processed/sentiment_agreement.md` after `make data-sentiment`. Topic labels are drafted by the local model and must be reviewed once by a person, then saved in `semantic/topic_labels.yaml`.
