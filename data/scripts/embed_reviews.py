"""Embed review chunks (and the few-shot example tables) with BGE-M3 and build indexes.

Resumable: only rows with a null embedding are processed. Run `make data-embed`.
"""

from __future__ import annotations

import argparse
import sys
import time

from _common import Settings, connect
from agent_core.embeddings import SentenceTransformerProvider

TABLES = [
    ("rag.review_chunks", "chunk_id", "text"),
    ("rag.sql_examples", "example_id", "question"),
    ("rag.intent_examples", "example_id", "utterance"),
]
FETCH = 512


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vector) + "]"


def embed_table(conn, provider, table: str, key: str, text_col: str, limit: int | None) -> int:
    total = conn.execute(f"SELECT count(*) FROM {table} WHERE embedding IS NULL").fetchone()[0]
    if limit:
        total = min(total, limit)
    done, started = 0, time.time()
    while done < total:
        rows = conn.execute(
            f"SELECT {key}, {text_col} FROM {table} WHERE embedding IS NULL ORDER BY {key} LIMIT %s",
            (min(FETCH, total - done),),
        ).fetchall()
        if not rows:
            break
        vectors = provider.embed([r[1] for r in rows])
        conn.execute(
            f"UPDATE {table} t SET embedding = v.e::vector "
            f"FROM (SELECT unnest(%s::bigint[]) AS id, unnest(%s::text[]) AS e) v WHERE t.{key} = v.id",
            ([r[0] for r in rows], [vector_literal(v) for v in vectors]),
        )
        conn.commit()
        done += len(rows)
        rate = done / max(time.time() - started, 1e-6)
        print(f"  {table}: {done:,}/{total:,} ({rate:.1f} rows/s)", flush=True)
    return done


def build_indexes(conn) -> None:
    print("Building indexes")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_chunks_embedding_hnsw ON rag.review_chunks "
        "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS ix_chunks_tsv ON rag.review_chunks USING gin (tsv)")
    conn.commit()
    conn.execute("ANALYZE rag.review_chunks")
    conn.commit()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="process at most this many rows per table")
    args = parser.parse_args()
    settings = Settings()
    provider = SentenceTransformerProvider(settings.embedding_model, settings.embedding_batch_size)
    if provider.dimension != 1024:
        print(f"Model dimension {provider.dimension} does not match vector(1024)", file=sys.stderr)
        return 1
    with connect() as conn:
        for table, key, text_col in TABLES:
            embed_table(conn, provider, table, key, text_col, args.limit)
        build_indexes(conn)
    return 0


if __name__ == "__main__":
    sys.exit(main())
