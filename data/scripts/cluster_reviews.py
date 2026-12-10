"""Cluster review embeddings into topics and extract c-TF-IDF keywords.

MiniBatchKMeans over BGE-M3 embeddings, then class-based TF-IDF over the review text of each
cluster. English labels come from data/semantic/topic_labels.yaml (human reviewed, applied
first). With --translate-labels the remaining labels are drafted by the local LLM and stored
with label_reviewed = false until a person reviews them.
"""

from __future__ import annotations

import argparse
import sys

import httpx
import numpy as np
import yaml
from _common import DATA_DIR, Settings, connect
from sklearn.cluster import MiniBatchKMeans
from sklearn.feature_extraction.text import CountVectorizer

LABELS_FILE = DATA_DIR / "semantic" / "topic_labels.yaml"
SEED = 42
TOP_WORDS = 10

PT_STOPWORDS = [
    "a",
    "o",
    "as",
    "os",
    "um",
    "uma",
    "uns",
    "umas",
    "de",
    "do",
    "da",
    "dos",
    "das",
    "em",
    "no",
    "na",
    "nos",
    "nas",
    "por",
    "para",
    "com",
    "sem",
    "sob",
    "sobre",
    "entre",
    "e",
    "ou",
    "mas",
    "que",
    "se",
    "como",
    "mais",
    "menos",
    "muito",
    "muita",
    "muitos",
    "muitas",
    "pouco",
    "ja",
    "nao",
    "sim",
    "so",
    "tambem",
    "ate",
    "foi",
    "fui",
    "foram",
    "ser",
    "era",
    "eram",
    "estar",
    "esta",
    "estao",
    "estava",
    "tem",
    "tinha",
    "tenho",
    "temos",
    "ao",
    "aos",
    "aquele",
    "aquela",
    "isso",
    "isto",
    "esse",
    "essa",
    "esses",
    "essas",
    "este",
    "esta",
    "estes",
    "estas",
    "meu",
    "minha",
    "meus",
    "minhas",
    "seu",
    "sua",
    "seus",
    "suas",
    "ele",
    "ela",
    "eles",
    "elas",
    "eu",
    "voce",
    "nos",
    "me",
    "te",
    "lhe",
    "lhes",
    "vez",
    "vezes",
    "ainda",
    "agora",
    "ontem",
    "hoje",
    "depois",
    "antes",
    "onde",
    "quando",
    "porque",
    "pois",
    "entao",
    "assim",
    "tudo",
    "todo",
    "toda",
    "todos",
    "todas",
    "nada",
    "algo",
    "bem",
    "mal",
    "produto",
    "produtos",
    "recebi",
    "comprei",
    "compra",
    "loja",
    "pedido",
]


def parse_vector(text: str) -> list[float]:
    return [float(x) for x in text[1:-1].split(",")]


def ctfidf_keywords(texts_by_cluster: dict[int, list[str]]) -> dict[int, list[str]]:
    clusters = sorted(texts_by_cluster)
    docs = [" ".join(texts_by_cluster[c]) for c in clusters]
    vectorizer = CountVectorizer(
        stop_words=PT_STOPWORDS,
        ngram_range=(1, 2),
        min_df=3,
        max_features=30000,
        strip_accents="unicode",
    )
    counts = vectorizer.fit_transform(docs).toarray().astype(float)
    words = np.array(vectorizer.get_feature_names_out())
    tf = counts / np.maximum(counts.sum(axis=1, keepdims=True), 1)
    avg_words = counts.sum() / len(clusters)
    idf = np.log(1 + avg_words / np.maximum(counts.sum(axis=0), 1))
    scores = tf * idf
    return {c: list(words[np.argsort(scores[i])[::-1][:TOP_WORDS]]) for i, c in enumerate(clusters)}


def draft_label(settings: Settings, keywords: list[str], examples: list[str]) -> str | None:
    prompt = (
        "Name this group of Portuguese customer reviews with an English label of two to four "
        "words. Reply with the label only.\nKeywords: "
        + ", ".join(keywords)
        + "\nExamples:\n"
        + "\n".join(f"- {e[:160]}" for e in examples)
    )
    try:
        response = httpx.post(
            f"{settings.llm_base_url}/chat/completions",
            json={"model": settings.llm_model, "temperature": 0, "max_tokens": 24,
                  "messages": [{"role": "user", "content": prompt}]},
            timeout=60,
        )  # fmt: skip
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"].strip().strip('."')[:60]
    except (httpx.HTTPError, KeyError, IndexError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--translate-labels", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    with connect() as conn:
        rows = conn.execute(
            "SELECT chunk_id, text, embedding::text FROM rag.review_chunks "
            "WHERE embedding IS NOT NULL ORDER BY chunk_id"
        ).fetchall()
        if len(rows) < settings.topic_clusters * 5:
            print("Too few embedded reviews. Run `make data-embed` first.", file=sys.stderr)
            return 1
        ids = [r[0] for r in rows]
        matrix = np.array([parse_vector(r[2]) for r in rows], dtype=np.float32)
        model = MiniBatchKMeans(
            n_clusters=settings.topic_clusters, random_state=SEED, n_init=3, batch_size=2048
        )
        assignment = model.fit_predict(matrix)
        texts: dict[int, list[str]] = {c: [] for c in range(settings.topic_clusters)}
        for row, cluster in zip(rows, assignment, strict=True):
            texts[int(cluster)].append(row[1])
        keywords = ctfidf_keywords(texts)

        reviewed: dict[int, str] = {}
        if LABELS_FILE.is_file():
            reviewed = {
                int(k): v for k, v in (yaml.safe_load(LABELS_FILE.read_text()) or {}).items()
            }

        conn.execute("TRUNCATE rag.review_topic_assignments, rag.review_topics CASCADE")
        for cluster in range(settings.topic_clusters):
            label, is_reviewed = reviewed.get(cluster), cluster in reviewed
            if label is None and args.translate_labels:
                label = draft_label(settings, keywords[cluster], texts[cluster][:3])
            conn.execute(
                "INSERT INTO rag.review_topics VALUES (%s, %s, %s, %s, %s)",
                (cluster, keywords[cluster], label, is_reviewed, len(texts[cluster])),
            )
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO rag.review_topic_assignments VALUES (%s, %s)",
                [(i, int(c)) for i, c in zip(ids, assignment, strict=True)],
            )
        conn.commit()
        conn.execute("SELECT sec.refresh_analytics()")
        conn.commit()
    for cluster in range(settings.topic_clusters):
        print(f"topic {cluster:2d} ({len(texts[cluster]):6,}): {', '.join(keywords[cluster][:6])}")
    print(
        f"Review and save labels in {LABELS_FILE.relative_to(DATA_DIR.parent)} (topic id: label)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
