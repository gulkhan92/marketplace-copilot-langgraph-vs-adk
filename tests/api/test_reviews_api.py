"""Review search, topics, sentiment trend, detail, public statistics, metadata, exports."""

from __future__ import annotations

import csv
import hashlib
import io
import struct

import psycopg
import pytest
from agent_core.embeddings import EmbeddingProvider  # noqa: F401
from expected import Expected
from marketplace_api.analytics.reviews import EmbeddingService

from .conftest import bearer, get_json, token_for

pytestmark = pytest.mark.db
R = "/api/v1/reviews"


class FakeProvider:
    """Deterministic embeddings: identical text gives an identical unit vector."""

    dimension = 1024

    def embed(self, texts):
        out = []
        for text in texts:
            digest = hashlib.sha256(text.encode()).digest()
            seed = struct.unpack("<8I", digest)
            vec = [((seed[i % 8] >> (i % 24)) & 0xFF) / 255.0 - 0.5 for i in range(self.dimension)]
            norm = sum(x * x for x in vec) ** 0.5
            out.append([x / norm for x in vec])
        return out


def vec_literal(vector) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vector) + "]"


@pytest.fixture
def embeddings(owner_dsn):
    """Stores embeddings for every review chunk and removes them afterwards."""
    provider = FakeProvider()
    with psycopg.connect(owner_dsn) as conn:
        texts = [
            r[0] for r in conn.execute("SELECT DISTINCT text FROM rag.review_chunks").fetchall()
        ]
        for text, vector in zip(texts, provider.embed(texts), strict=True):
            conn.execute(
                "UPDATE rag.review_chunks SET embedding = CAST(%s AS vector) WHERE text = %s",
                (vec_literal(vector), text),
            )
        conn.commit()
    yield provider
    with psycopg.connect(owner_dsn) as conn:
        conn.execute("UPDATE rag.review_chunks SET embedding = NULL")
        conn.commit()


@pytest.fixture
def enrichment(owner_dsn):
    """Sentiment and two topics for every chunk, removed afterwards."""
    with psycopg.connect(owner_dsn) as conn:
        conn.execute(
            "INSERT INTO rag.review_topics (topic_id, keywords, label_en, size) VALUES "
            "(1, ARRAY['entrega','prazo'], 'delivery delay', 0), (2, ARRAY['qualidade'], 'praise', 0)"
        )
        conn.execute(
            "INSERT INTO rag.review_sentiment (chunk_id, label, score, model) "
            "SELECT chunk_id, CASE WHEN score >= 4 THEN 'positive' WHEN score = 3 THEN 'neutral' "
            "ELSE 'negative' END, 0.9, 'test' FROM rag.review_chunks"
        )
        conn.execute(
            "INSERT INTO rag.review_topic_assignments (chunk_id, topic_id) "
            "SELECT chunk_id, CASE WHEN score <= 2 THEN 1 ELSE 2 END FROM rag.review_chunks"
        )
        conn.execute("SELECT sec.refresh_analytics()")
        conn.commit()
    yield
    with psycopg.connect(owner_dsn) as conn:
        conn.execute("DELETE FROM rag.review_topic_assignments")
        conn.execute("DELETE FROM rag.review_sentiment")
        conn.execute("DELETE FROM rag.review_topics")
        conn.execute("SELECT sec.refresh_analytics()")
        conn.commit()


@pytest.fixture
async def analyst(client) -> str:
    return await token_for(client, "analyst")


async def test_keyword_search_finds_and_highlights(client, analyst) -> None:
    body = await get_json(client, f"{R}/search", analyst, q="entrega atrasou", mode="keyword")
    assert body["mode_used"] == "keyword" and body["total"] > 0
    for hit in body["results"]:
        assert "atras" in hit["text"].lower()
        assert "⟦" in hit["highlight"] and hit["language"] == "pt"
    scores = [h["relevance"] for h in body["results"]]
    assert scores == sorted(scores, reverse=True)


async def test_hybrid_degrades_to_keywords_without_embeddings(client, analyst) -> None:
    body = await get_json(client, f"{R}/search", analyst, q="produto qualidade")
    assert body["mode_requested"] == "hybrid" and body["mode_used"] == "keyword"
    assert body["degraded_reason"]
    unavailable = await client.get(
        f"{R}/search", headers=bearer(analyst), params={"q": "produto", "mode": "semantic"}
    )
    assert unavailable.status_code == 503
    assert unavailable.json()["type"].endswith("semantic-search-unavailable")


async def test_hybrid_and_semantic_search_with_vectors(
    make_client, embeddings, analyst_token=None
) -> None:
    client = await make_client()
    client.app.state.embedder = EmbeddingService("fake", 8, True, provider=embeddings)
    token = await token_for(client, "analyst")
    text = "Qualidade excelente, recomendo a loja."
    semantic = await get_json(client, f"{R}/search", token, q=text, mode="semantic")
    assert semantic["mode_used"] == "semantic"
    assert semantic["results"][0]["text"] == text  # identical vector is the nearest
    hybrid = await get_json(client, f"{R}/search", token, q=text, mode="hybrid")
    assert hybrid["mode_used"] == "hybrid" and hybrid["degraded_reason"] is None
    assert hybrid["results"][0]["text"] == text
    assert hybrid["results"][0]["relevance"] > semantic["results"][0]["relevance"]


async def test_filters_and_pagination(client, analyst) -> None:
    all_hits = await get_json(
        client, f"{R}/search", analyst, q="produto", mode="keyword", page_size=50
    )
    assert all_hits["total"] >= 3
    first = await get_json(
        client, f"{R}/search", analyst, q="produto", mode="keyword", page_size=2, page=1
    )
    second = await get_json(
        client, f"{R}/search", analyst, q="produto", mode="keyword", page_size=2, page=2
    )
    assert len(first["results"]) == 2 and first["has_more"] is True
    assert {h["id"] for h in first["results"]}.isdisjoint({h["id"] for h in second["results"]})
    low = await get_json(
        client, f"{R}/search", analyst, q="produto", mode="keyword", score_max=2, page_size=50
    )
    assert low["results"] and all(h["score"] <= 2 for h in low["results"])
    sp = await get_json(
        client, f"{R}/search", analyst, q="produto", mode="keyword", state="SP", page_size=50
    )
    assert sp["results"] and all(h["state"] == "SP" for h in sp["results"])
    beyond = await get_json(client, f"{R}/search", analyst, q="produto", mode="keyword", page=20)
    assert beyond["results"] == [] and beyond["has_more"] is False


async def test_search_validation(client, analyst) -> None:
    headers = bearer(analyst)
    assert (await client.get(f"{R}/search", headers=headers)).status_code == 422
    assert (await client.get(f"{R}/search", headers=headers, params={"q": "a"})).status_code == 422
    assert (
        await client.get(f"{R}/search", headers=headers, params={"q": "x" * 301})
    ).status_code == 422
    bad = await client.get(
        f"{R}/search", headers=headers, params={"q": "produto", "score_min": 5, "score_max": 1}
    )
    assert bad.status_code == 422
    # Operators and quotes are treated as text, never as SQL or query syntax errors.
    for q in ["'; DROP TABLE rag.review_chunks; --", '"unbalanced', "a & | ! ( b", "\\ \\"]:
        assert (
            await client.get(f"{R}/search", headers=headers, params={"q": q, "mode": "keyword"})
        ).status_code == 200


async def test_viewer_cannot_search(client) -> None:
    token = await token_for(client, "viewer")
    assert (
        await client.get(f"{R}/search", headers=bearer(token), params={"q": "produto"})
    ).status_code == 403
    assert (await client.get(f"{R}/1", headers=bearer(token))).status_code == 403


async def test_seller_search_and_detail_are_scoped(client, owner_dsn, demo_users) -> None:
    token = await token_for(client, "seller")
    own = demo_users["own_seller"]
    body = await get_json(client, f"{R}/search", token, q="produto", mode="keyword", page_size=50)
    assert body["results"] and all(h["seller_id"] == own for h in body["results"])
    with psycopg.connect(owner_dsn) as conn:
        foreign = conn.execute(
            "SELECT chunk_id FROM rag.review_chunks WHERE seller_id <> %s LIMIT 1", (own,)
        ).fetchone()[0]
        mine = conn.execute(
            "SELECT chunk_id FROM rag.review_chunks WHERE seller_id = %s LIMIT 1", (own,)
        ).fetchone()[0]
    assert (await client.get(f"{R}/{foreign}", headers=bearer(token))).status_code == 404
    assert (await client.get(f"{R}/{mine}", headers=bearer(token))).status_code == 200


async def test_review_detail(client, analyst, enrichment, owner_dsn) -> None:
    with psycopg.connect(owner_dsn) as conn:
        chunk = conn.execute(
            "SELECT chunk_id, text, score FROM rag.review_chunks ORDER BY chunk_id LIMIT 1"
        ).fetchone()
    body = await get_json(client, f"{R}/{chunk[0]}", analyst)
    assert body["text"] == chunk[1] and body["score"] == chunk[2]
    assert body["sentiment"] in ("positive", "neutral", "negative") and body["topic"]
    assert (await client.get(f"{R}/999999999", headers=bearer(analyst))).status_code == 404
    assert (await client.get(f"{R}/abc", headers=bearer(analyst))).status_code == 422


async def test_topics_and_sentiment_trend(client, analyst, enrichment, owner_dsn) -> None:
    with psycopg.connect(owner_dsn) as conn:
        total = conn.execute("SELECT count(*) FROM rag.review_chunks").fetchone()[0]
        low = conn.execute("SELECT count(*) FROM rag.review_chunks WHERE score <= 2").fetchone()[0]
    topics = await get_json(client, f"{R}/topics", analyst)
    assert topics["total_reviews"] == total
    by_label = {t["label"]: t for t in topics["topics"]}
    assert by_label["delivery delay"]["reviews"] == low
    assert by_label["delivery delay"]["negative_share"] == 1.0
    assert sum(t["share"] for t in topics["topics"]) == pytest.approx(1.0)
    trend = await get_json(client, f"{R}/sentiment-trend", analyst, grain="month")
    assert sum(p["reviews"] for p in trend["points"]) > 0
    assert all(
        p["positive_share"] is None or 0 <= p["positive_share"] <= 1 for p in trend["points"]
    )


async def test_public_stats(make_client, synthetic_dir) -> None:
    client = await make_client()
    expected = Expected(synthetic_dir)
    response = await client.get("/api/v1/public/stats")
    assert response.status_code == 200
    body = response.json()
    assert body["orders"] == len(expected.orders) and body["sellers"] == 6
    assert body["customers"] == expected.customers["customer_unique_id"].nunique()
    assert body["written_reviews"] == expected.written_reviews()
    assert "Illustrative scenario" in body["note"] and "CC BY-NC-SA" in body["source"]
    assert response.headers["cache-control"].startswith("public, max-age=")
    again = await client.get(
        "/api/v1/public/stats", headers={"If-None-Match": response.headers["etag"]}
    )
    assert again.status_code == 304
    revenue_keys = {"gmv", "revenue", "payment_value"}
    assert revenue_keys.isdisjoint(body)


async def test_public_stats_is_rate_limited(make_client) -> None:
    client = await make_client(public_rate_limit="3/minute")
    statuses = [(await client.get("/api/v1/public/stats")).status_code for _ in range(5)]
    assert statuses == [200, 200, 200, 429, 429]


async def test_filter_metadata(client, analyst) -> None:
    body = await get_json(client, "/api/v1/meta/filters", analyst)
    assert len(body["states"]) == 27
    assert "unknown" in {c["name"] for c in body["categories"]}
    assert body["date_bounds"]["date_from"] <= body["default_range"]["date_from"]
    assert body["default_range"]["date_to"] <= body["date_bounds"]["date_to"]
    assert {m["name"] for m in body["metrics"]} >= {
        "gmv",
        "on_time_rate",
        "estimated_commission_revenue",
    }
    assert body["commission_rate_default"] == 0.1
    assert len(body["sellers"]) == 6


async def test_filter_metadata_for_a_seller_is_scoped(client, demo_users) -> None:
    token = await token_for(client, "seller")
    body = await get_json(client, "/api/v1/meta/filters", token)
    assert body["sellers"] == [demo_users["own_seller"]]


async def test_metrics_export(client, analyst, owner_dsn, expected=None) -> None:
    response = await client.get(
        "/api/v1/exports/metrics.csv",
        headers=bearer(analyst),
        params={"metrics": ["gmv", "orders"], "dimensions": "state", "date_from": "2017-01-01"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"].startswith('attachment; filename="metrics-')
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0] == ["state", "gmv", "orders"] and len(rows) == 4
    with psycopg.connect(owner_dsn) as conn:
        entry = conn.execute(
            "SELECT detail FROM app.audit_log WHERE action = 'data_export' ORDER BY audit_id DESC LIMIT 1"
        ).fetchone()[0]
    assert entry["metrics"] == ["gmv", "orders"] and entry["rows"] == 3


async def test_export_rejects_unsupported_combinations_and_unknown_metrics(client, analyst) -> None:
    headers = bearer(analyst)
    unknown = await client.get(
        "/api/v1/exports/metrics.csv", headers=headers, params={"metrics": "nonsense"}
    )
    assert unknown.status_code == 422 and unknown.json()["type"].endswith("unsupported-query")
    mixed = await client.get(
        "/api/v1/exports/metrics.csv",
        headers=headers,
        params={"metrics": ["total_payment_value", "on_time_rate"], "dimensions": "payment_type"},
    )
    assert mixed.status_code == 422
    injected = await client.get(
        "/api/v1/exports/metrics.csv", headers=headers, params={"metrics": "gmv; DROP TABLE x"}
    )
    assert injected.status_code == 422


async def test_reviews_export_neutralizes_formulas_and_is_scoped(
    client, analyst, owner_dsn, demo_users
) -> None:
    with psycopg.connect(owner_dsn) as conn:
        chunk = conn.execute(
            "SELECT chunk_id, text FROM rag.review_chunks ORDER BY chunk_id LIMIT 1"
        ).fetchone()
        conn.execute(
            "UPDATE rag.review_chunks SET text = '=HYPERLINK(\"http://x\")' WHERE chunk_id = %s",
            (chunk[0],),
        )
        conn.commit()
    try:
        response = await client.get(
            "/api/v1/exports/reviews.csv", headers=bearer(analyst), params={"limit": 1000}
        )
        assert response.status_code == 200
        cells = [row[-1] for row in csv.reader(io.StringIO(response.text))][1:]
        assert '\'=HYPERLINK("http://x")' in cells
        assert not any(c.startswith("=") for c in cells)
        token = await token_for(client, "seller")
        own = await client.get(
            "/api/v1/exports/reviews.csv", headers=bearer(token), params={"limit": 1000}
        )
        with psycopg.connect(owner_dsn) as conn:
            n = conn.execute(
                "SELECT count(*) FROM rag.review_chunks WHERE seller_id = %s",
                (demo_users["own_seller"],),
            ).fetchone()[0]
        assert len(list(csv.reader(io.StringIO(own.text)))) - 1 == n
    finally:
        with psycopg.connect(owner_dsn) as conn:
            conn.execute(
                "UPDATE rag.review_chunks SET text = %s WHERE chunk_id = %s", (chunk[1], chunk[0])
            )
            conn.commit()


async def test_exports_are_audited_per_actor(client, analyst, owner_dsn) -> None:
    await client.get(
        "/api/v1/exports/reviews.csv", headers=bearer(analyst), params={"q": "produto"}
    )
    with psycopg.connect(owner_dsn) as conn:
        action, resource, ip_hash = conn.execute(
            "SELECT action, resource, ip_hash FROM app.audit_log ORDER BY audit_id DESC LIMIT 1"
        ).fetchone()
    assert (action, resource) == ("data_export", "export:reviews")
    assert ip_hash and len(ip_hash) == 64


# Contact form ---------------------------------------------------------------------------------
CONTACT = {
    "name": "Ada Example",
    "email": "Ada@Example.com",
    "company": "Example Marketplace",
    "message": "We would like to see the platform on our own data.",
}


async def contact_rows(owner_dsn: str) -> list[tuple]:
    with psycopg.connect(owner_dsn) as conn:
        return conn.execute(
            "SELECT name, email, company, message FROM app.contact_requests ORDER BY created_at"
        ).fetchall()


async def test_a_contact_request_is_stored(make_client, owner_dsn) -> None:
    with psycopg.connect(owner_dsn) as conn:
        conn.execute("DELETE FROM app.contact_requests")
        conn.commit()
    client = await make_client()
    response = await client.post("/api/v1/public/contact", json=CONTACT)
    assert response.status_code == 201 and response.json() == {"status": "received"}
    rows = await contact_rows(owner_dsn)
    assert rows == [("Ada Example", "ada@example.com", "Example Marketplace", CONTACT["message"])]


async def test_the_honeypot_is_answered_like_a_success_and_not_stored(
    make_client, owner_dsn
) -> None:
    before = len(await contact_rows(owner_dsn))
    client = await make_client()
    response = await client.post(
        "/api/v1/public/contact", json=CONTACT | {"website": "http://spam"}
    )
    assert response.status_code == 201 and response.json() == {"status": "received"}
    assert len(await contact_rows(owner_dsn)) == before


@pytest.mark.parametrize(
    "change",
    [
        {"email": "not-an-email"},
        {"name": " "},
        {"message": "short"},
        {"message": "x" * 4001},
        {"unexpected": "field"},
    ],
)
async def test_an_invalid_contact_request_is_rejected(make_client, change) -> None:
    client = await make_client()
    response = await client.post("/api/v1/public/contact", json=CONTACT | change)
    assert response.status_code == 422
    assert "not-an-email" not in response.text


async def test_the_contact_form_is_rate_limited(make_client) -> None:
    client = await make_client(contact_rate_limit="2/hour")
    statuses = [
        (await client.post("/api/v1/public/contact", json=CONTACT | {"website": "x"})).status_code
        for _ in range(4)
    ]
    assert statuses == [201, 201, 429, 429]
