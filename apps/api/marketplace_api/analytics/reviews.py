"""Hybrid review search (full text plus vector similarity, fused with reciprocal rank fusion)."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Literal

import anyio
import structlog
from agent_core.embeddings import EmbeddingProvider
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .engine import Row, fetch
from .filters import AnalyticsFilters

log = structlog.get_logger(__name__)

RRF_K = 60
CANDIDATES = 100
MAX_RESULTS = 200
HIGHLIGHT_OPTIONS = "StartSel=⟦, StopSel=⟧, MaxFragments=2, MaxWords=30, MinWords=10"
SearchMode = Literal["hybrid", "keyword", "semantic"]
RETRY_AFTER_FAILURE_SECONDS = 300


class SemanticUnavailableError(RuntimeError):
    pass


class EmbeddingService:
    """Loads the embedding model lazily and at most once. A failed load disables semantic
    search for a cool-down period instead of failing every request."""

    def __init__(
        self,
        model_name: str,
        batch_size: int,
        enabled: bool,
        provider: EmbeddingProvider | None = None,
    ) -> None:
        self.model_name = model_name
        self.batch_size = batch_size
        self.enabled = enabled
        self._provider = provider
        self._failed_at: float | None = None
        self._lock = asyncio.Lock()

    @property
    def available(self) -> bool:
        if self._provider is not None:
            return True
        if not self.enabled:
            return False
        return self._failed_at is None or time.monotonic() - self._failed_at > (
            RETRY_AFTER_FAILURE_SECONDS
        )

    async def _load(self) -> EmbeddingProvider:
        async with self._lock:
            if self._provider is None:
                from agent_core.embeddings import SentenceTransformerProvider

                def build() -> EmbeddingProvider:
                    return SentenceTransformerProvider(self.model_name, self.batch_size)

                try:
                    self._provider = await anyio.to_thread.run_sync(build)
                except Exception as exc:
                    self._failed_at = time.monotonic()
                    log.warning("embedding_model_unavailable", error_type=type(exc).__name__)
                    raise SemanticUnavailableError(
                        "The embedding model could not be loaded."
                    ) from exc
            return self._provider

    async def embed(self, query: str) -> list[float]:
        if not self.available:
            raise SemanticUnavailableError("Semantic search is not available.")
        provider = await self._load()
        vectors = await anyio.to_thread.run_sync(provider.embed, [query])
        return vectors[0]


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vector) + "]"


@dataclass(frozen=True)
class ReviewFilters:
    filters: AnalyticsFilters
    score_min: int | None = None
    score_max: int | None = None
    sentiment: tuple[str, ...] = ()
    topic_id: tuple[int, ...] = ()

    def clauses(self, alias: str = "c") -> tuple[list[str], dict[str, Any]]:
        clauses: list[str] = []
        params: dict[str, Any] = {}
        f = self.filters
        if f.state:
            clauses.append(f"{alias}.state = ANY(:f_state)")
            params["f_state"] = list(f.state)
        if f.category:
            clauses.append(f"{alias}.category = ANY(:f_category)")
            params["f_category"] = list(f.category)
        if f.seller_id:
            clauses.append(f"{alias}.seller_id = ANY(:f_seller)")
            params["f_seller"] = list(f.seller_id)
        if f.date_from:
            clauses.append(f"{alias}.created_at >= :f_from")
            params["f_from"] = f.date_from
        if f.date_to:
            clauses.append(f"{alias}.created_at < CAST(:f_to AS date) + 1")
            params["f_to"] = f.date_to
        if self.score_min is not None:
            clauses.append(f"{alias}.score >= :f_smin")
            params["f_smin"] = self.score_min
        if self.score_max is not None:
            clauses.append(f"{alias}.score <= :f_smax")
            params["f_smax"] = self.score_max
        if self.sentiment:
            clauses.append(
                "EXISTS (SELECT 1 FROM rag.review_sentiment s "
                f"WHERE s.chunk_id = {alias}.chunk_id AND s.label = ANY(:f_sent))"
            )
            params["f_sent"] = list(self.sentiment)
        if self.topic_id:
            clauses.append(
                "EXISTS (SELECT 1 FROM rag.review_topic_assignments a "
                f"WHERE a.chunk_id = {alias}.chunk_id AND a.topic_id = ANY(:f_topic))"
            )
            params["f_topic"] = list(self.topic_id)
        return clauses, params


@dataclass(frozen=True)
class SearchOutcome:
    rows: list[Row]
    total: int
    mode_used: str
    degraded_reason: str | None


async def search_reviews(
    session: AsyncSession,
    embedder: EmbeddingService,
    query: str,
    mode: SearchMode,
    flt: ReviewFilters,
    offset: int,
    limit: int,
) -> SearchOutcome:
    clauses, params = flt.clauses()
    where = "".join(f" AND {c}" for c in clauses)
    params |= {"q": query, "cand": CANDIDATES, "k": RRF_K, "offset": offset, "limit": limit}
    params["max_results"] = MAX_RESULTS

    use_semantic = mode in ("hybrid", "semantic")
    use_keyword = mode in ("hybrid", "keyword")
    degraded: str | None = None
    vector: str | None = None
    if use_semantic:
        try:
            vector = vector_literal(await embedder.embed(query))
        except SemanticUnavailableError as exc:
            if mode == "semantic":
                raise
            use_semantic, degraded = False, str(exc)
    if use_semantic:
        has_vectors = (
            await fetch(
                session,
                "SELECT EXISTS (SELECT 1 FROM rag.review_chunks WHERE embedding IS NOT NULL) AS ok",
            )
        )[0]["ok"]
        if not has_vectors:
            if mode == "semantic":
                raise SemanticUnavailableError("No review embeddings are stored yet.")
            use_semantic, degraded = False, "No review embeddings are stored yet."
    if not use_keyword and not use_semantic:
        raise SemanticUnavailableError("Semantic search is not available.")

    parts: list[str] = []
    if use_keyword:
        parts.append(
            "SELECT c.chunk_id, row_number() OVER (ORDER BY "
            "ts_rank_cd(c.tsv, websearch_to_tsquery('portuguese', :q)) DESC, c.chunk_id) AS rnk "
            "FROM rag.review_chunks c "
            f"WHERE c.tsv @@ websearch_to_tsquery('portuguese', :q){where} "
            "ORDER BY ts_rank_cd(c.tsv, websearch_to_tsquery('portuguese', :q)) DESC, c.chunk_id "
            "LIMIT :cand"
        )
    if use_semantic:
        params["vec"] = vector
        await session.execute(
            text(
                "SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true), "
                "set_config('hnsw.ef_search', '100', true)"
            )
        )
        parts.append(
            "SELECT c.chunk_id, row_number() OVER (ORDER BY c.embedding <=> CAST(:vec AS vector), "
            "c.chunk_id) AS rnk FROM rag.review_chunks c "
            f"WHERE c.embedding IS NOT NULL{where} "
            "ORDER BY c.embedding <=> CAST(:vec AS vector), c.chunk_id LIMIT :cand"
        )
    union = " UNION ALL ".join(f"(SELECT * FROM ({p}) x{i})" for i, p in enumerate(parts))
    sql = f"""
        WITH ranked AS ({union}),
        fused AS (
            SELECT chunk_id, sum(1.0 / (:k + rnk)) AS relevance FROM ranked GROUP BY chunk_id
            ORDER BY relevance DESC, chunk_id LIMIT :max_results
        ), page AS (
            SELECT chunk_id, relevance, count(*) OVER () AS total FROM fused
            ORDER BY relevance DESC, chunk_id OFFSET :offset LIMIT :limit
        )
        SELECT c.chunk_id AS id, c.text, c.score, c.language, c.state, c.category, c.seller_id,
               c.created_at, s.label AS sentiment, t.label_en AS topic,
               ts_headline('portuguese', c.text, websearch_to_tsquery('portuguese', :q),
                           '{HIGHLIGHT_OPTIONS}') AS highlight,
               p.relevance, p.total
        FROM page p
        JOIN rag.review_chunks c USING (chunk_id)
        LEFT JOIN rag.review_sentiment s USING (chunk_id)
        LEFT JOIN rag.review_topic_assignments a USING (chunk_id)
        LEFT JOIN rag.review_topics t ON t.topic_id = a.topic_id
        ORDER BY p.relevance DESC, c.chunk_id
    """
    rows = await fetch(session, sql, params)
    total = int(rows[0]["total"]) if rows else await _count_total(session, sql, params, offset)
    used = "hybrid" if use_keyword and use_semantic else ("keyword" if use_keyword else "semantic")
    return SearchOutcome(rows, total, used, degraded)


async def _count_total(session: AsyncSession, sql: str, params: dict[str, Any], offset: int) -> int:
    """When a page past the end is requested the window count is lost. Recount page one."""
    if offset == 0:
        return 0
    first = await fetch(session, sql, params | {"offset": 0, "limit": 1})
    return int(first[0]["total"]) if first else 0
