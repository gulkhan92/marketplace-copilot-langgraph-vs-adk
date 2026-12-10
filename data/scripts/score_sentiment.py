"""Score sentiment for every review chunk with an offline multilingual model.

Verify the license on the model card before redistributing results. Writes
rag.review_sentiment and data/processed/sentiment_agreement.md (agreement with star rating).
Resumable: only chunks without a sentiment row are scored.
"""

from __future__ import annotations

import sys

from _common import PROCESSED_DIR, Settings, connect

BATCH = 64
LABELS = {"positive": "positive", "neutral": "neutral", "negative": "negative",
          "pos": "positive", "neu": "neutral", "neg": "negative"}  # fmt: skip


def star_to_label(score: int) -> str:
    return "positive" if score >= 4 else "negative" if score <= 2 else "neutral"


def main() -> int:
    import torch
    from transformers import pipeline

    settings = Settings()
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    classify = pipeline(
        "text-classification", model=settings.sentiment_model, device=device,
        truncation=True, max_length=256,
    )  # fmt: skip
    with connect() as conn:
        pending = conn.execute(
            "SELECT c.chunk_id, c.text FROM rag.review_chunks c "
            "LEFT JOIN rag.review_sentiment s USING (chunk_id) WHERE s.chunk_id IS NULL ORDER BY 1"
        ).fetchall()
        print(f"Scoring {len(pending):,} chunks on {device}")
        for start in range(0, len(pending), BATCH * 8):
            block = pending[start : start + BATCH * 8]
            results = classify([r[1] for r in block], batch_size=BATCH)
            rows = [
                (r[0], LABELS[x["label"].lower()], float(x["score"]), settings.sentiment_model)
                for r, x in zip(block, results, strict=True)
            ]
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO rag.review_sentiment VALUES (%s, %s, %s, %s) "
                    "ON CONFLICT (chunk_id) DO UPDATE SET label = EXCLUDED.label, "
                    "score = EXCLUDED.score, model = EXCLUDED.model",
                    rows,
                )
            conn.commit()
            print(f"  {min(start + len(block), len(pending)):,}/{len(pending):,}", flush=True)

        conn.execute("SELECT sec.refresh_analytics()")
        conn.commit()
        rows = conn.execute(
            "SELECT c.score, s.label, count(*) FROM rag.review_chunks c "
            "JOIN rag.review_sentiment s USING (chunk_id) GROUP BY 1, 2 ORDER BY 1, 2"
        ).fetchall()
    total = sum(r[2] for r in rows)
    agree = sum(r[2] for r in rows if star_to_label(r[0]) == r[1])
    lines = [
        "# Sentiment agreement with star rating", "",
        f"Model: {settings.sentiment_model}", "",
        "Mapping: 4 to 5 stars positive, 3 stars neutral, 1 to 2 stars negative.", "",
        f"Overall agreement: {agree / max(total, 1):.1%} of {total:,} written reviews.", "",
        "| Stars | Label | Reviews |", "|---|---|---|",
    ]  # fmt: skip
    lines += [f"| {s} | {label} | {n:,} |" for s, label, n in rows]
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    (PROCESSED_DIR / "sentiment_agreement.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Agreement with star rating: {agree / max(total, 1):.1%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
