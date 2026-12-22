"""Review Intelligence endpoints."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ..analytics import service
from ..analytics.context import AnalyticsContext, make_context_dependency
from ..analytics.engine import fetch
from ..analytics.models import (
    ReviewDetail,
    ReviewHit,
    ReviewSearchResponse,
    ScoreDistribution,
    SentimentPoint,
    SentimentTrendResponse,
    TopicRow,
    TopicsResponse,
    Translation,
    TranslationRequest,
)
from ..analytics.periods import DateRange, fill_periods
from ..analytics.reviews import (
    EmbeddingService,
    ReviewFilters,
    SemanticUnavailableError,
    search_reviews,
)
from ..analytics.translate import TranslationUnavailableError, Translator
from ..deps import Principal, get_scoped_db, require_permission
from ..errors import ProblemError, problem_responses
from ..security.permissions import Permission

router = APIRouter(prefix="/reviews", tags=["reviews"])
Ctx = Annotated[AnalyticsContext, Depends(make_context_dependency(Permission.ANALYTICS_READ))]
SearchCtx = Annotated[AnalyticsContext, Depends(make_context_dependency(Permission.REVIEWS_SEARCH))]
COMMON = problem_responses(401, 403, 422)
Sentiment = Literal["positive", "neutral", "negative"]


async def review_window(ctx: AnalyticsContext, session: AsyncSession) -> DateRange:
    """The requested range, with open ends taken from the review dates visible to the caller."""
    f = ctx.filters
    if f.date_from and f.date_to:
        return DateRange(f.date_from, f.date_to)
    row = (
        await fetch(
            session,
            "SELECT min(created_date) AS first, max(created_date) AS last FROM core.fact_reviews",
        )
    )[0]
    today = date.today()
    return DateRange(f.date_from or row["first"] or today, f.date_to or row["last"] or today)


def get_embedder(request: Request) -> EmbeddingService:
    embedder: EmbeddingService = request.app.state.embedder
    return embedder


@router.get(
    "/search",
    response_model=ReviewSearchResponse,
    summary="Search reviews",
    responses={**COMMON, **problem_responses(503)},
)
async def search(
    ctx: SearchCtx,
    embedder: Annotated[EmbeddingService, Depends(get_embedder)],
    q: Annotated[
        str, Query(min_length=2, max_length=300, description="Portuguese or English text")
    ],
    mode: Annotated[Literal["hybrid", "keyword", "semantic"], Query()] = "hybrid",
    score_min: Annotated[int | None, Query(ge=1, le=5)] = None,
    score_max: Annotated[int | None, Query(ge=1, le=5)] = None,
    sentiment: Annotated[list[Sentiment] | None, Query()] = None,
    topic_id: Annotated[list[int] | None, Query(max_length=20)] = None,
    page: Annotated[int, Query(ge=1, le=20)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 10,
) -> Response:
    """Hybrid search over review text. Full text search (Portuguese configuration) and vector
    similarity are fused with reciprocal rank fusion. When the embedding model or stored vectors
    are not available the search falls back to keywords and reports `mode_used` and
    `degraded_reason`. Matches are marked with the characters ⟦ and ⟧ and must be escaped by
    the client before display. At most 200 results are ranked."""
    flt = ReviewFilters(
        ctx.filters, score_min, score_max, tuple(sentiment or ()), tuple(topic_id or ())
    )
    if score_min is not None and score_max is not None and score_min > score_max:
        raise ProblemError(422, "invalid-score-range", "Invalid score range", None)

    async def compute(session: AsyncSession) -> ReviewSearchResponse:
        try:
            outcome = await search_reviews(
                session, embedder, q, mode, flt, (page - 1) * page_size, page_size
            )
        except SemanticUnavailableError as exc:
            raise ProblemError(
                503, "semantic-search-unavailable", "Semantic search unavailable", str(exc)
            ) from exc
        hits = [
            ReviewHit(
                id=r["id"],
                text=r["text"],
                highlight=r["highlight"],
                score=r["score"],
                language=r["language"],
                state=(r["state"] or "").strip() or None,
                category=r["category"],
                seller_id=r["seller_id"],
                created_at=r["created_at"],
                sentiment=r["sentiment"],
                topic=r["topic"],
                relevance=float(r["relevance"]),
            )
            for r in outcome.rows
        ]
        return ReviewSearchResponse(
            query=q,
            mode_requested=mode,
            mode_used=outcome.mode_used,
            degraded_reason=outcome.degraded_reason,
            page=page,
            page_size=page_size,
            total=outcome.total,
            has_more=page * page_size < outcome.total,
            results=hits,
        )

    params = {
        "q": q,
        "mode": mode,
        "smin": score_min,
        "smax": score_max,
        "sent": sorted(sentiment or []),
        "topic": sorted(topic_id or []),
        "page": page,
        "size": page_size,
        "semantic": embedder.available,
    }
    return await ctx.respond("review-search", params, compute)


@router.get("/topics", response_model=TopicsResponse, summary="Review topics", responses=COMMON)
async def topics(ctx: Ctx, limit: Annotated[int, Query(ge=1, le=50)] = 20) -> Response:
    """Topics found by clustering the written reviews, with size, average score and the share
    of negative reviews, for the selected filters."""

    async def compute(session: AsyncSession) -> TopicsResponse:
        flt = ReviewFilters(ctx.filters)
        clauses, params = flt.clauses("c")
        where = "".join(f" AND {c}" for c in clauses)
        rows = await fetch(
            session,
            "SELECT t.topic_id, t.label_en, t.keywords, count(*) AS reviews, "
            "avg(c.score) AS avg_score, "
            "avg((s.label = 'negative')::int) FILTER (WHERE s.label IS NOT NULL) AS negative_share "
            "FROM rag.review_topic_assignments a "
            "JOIN rag.review_chunks c ON c.chunk_id = a.chunk_id "
            "JOIN rag.review_topics t ON t.topic_id = a.topic_id "
            f"LEFT JOIN rag.review_sentiment s ON s.chunk_id = c.chunk_id WHERE true{where} "
            "GROUP BY 1, 2, 3 ORDER BY reviews DESC, t.topic_id LIMIT :limit",
            params | {"limit": limit},
        )
        total = (
            await fetch(
                session,
                f"SELECT count(*) AS n FROM rag.review_chunks c WHERE true{where}",
                params,
            )
        )[0]["n"]
        return TopicsResponse(
            total_reviews=int(total),
            topics=[
                TopicRow(
                    topic_id=r["topic_id"],
                    label=r["label_en"],
                    keywords=list(r["keywords"]),
                    reviews=int(r["reviews"]),
                    share=int(r["reviews"]) / total if total else 0.0,
                    avg_score=r["avg_score"],
                    negative_share=r["negative_share"],
                )
                for r in rows
            ],
        )

    return await ctx.respond("review-topics", {"limit": limit}, compute)


@router.get(
    "/sentiment-trend",
    response_model=SentimentTrendResponse,
    summary="Sentiment over time",
    responses=COMMON,
)
async def sentiment_trend(ctx: Ctx, grain: Literal["week", "month"] = "month") -> Response:
    """Review count, average score and the positive and negative share of written reviews by
    period."""

    async def compute(session: AsyncSession) -> SentimentTrendResponse:
        window = await review_window(ctx, session)
        metrics = [
            "review_count",
            "avg_review_score",
            "positive_sentiment_share",
            "negative_sentiment_share",
        ]
        spec = ctx.engine.spec(metrics, ctx.filters, window, grain=grain, limit=10_000)
        rows, unavailable = await ctx.engine.run_merged(session, spec)
        if unavailable:
            raise ProblemError(
                422,
                "unsupported-filter",
                "Unsupported filter",
                "This view supports date, state, category and seller filters.",
            )
        by_period = {r["period"]: r for r in rows}
        points = []
        for p in fill_periods(window, grain):
            r = by_period.get(p, {})
            points.append(
                SentimentPoint(
                    period=p,
                    reviews=r.get("review_count") or 0,
                    avg_score=r.get("avg_review_score"),
                    positive_share=r.get("positive_sentiment_share"),
                    negative_share=r.get("negative_sentiment_share"),
                )
            )
        return SentimentTrendResponse(
            grain=grain, period=service.period_model(window), points=points
        )

    return await ctx.respond("sentiment-trend", {"grain": grain}, compute)


@router.get(
    "/score-distribution",
    response_model=ScoreDistribution,
    summary="Review score distribution",
    responses=COMMON,
)
async def score_distribution(ctx: Ctx) -> Response:
    """Number of written reviews per star rating for the selected filters."""

    async def compute(session: AsyncSession) -> ScoreDistribution:
        clauses, params = ReviewFilters(ctx.filters).clauses("c")
        where = "".join(f" AND {c}" for c in clauses)
        rows = await fetch(
            session,
            f"SELECT c.score, count(*) AS n FROM rag.review_chunks c WHERE true{where} GROUP BY 1",
            params,
        )
        counts = [0, 0, 0, 0, 0]
        for r in rows:
            if 1 <= int(r["score"]) <= 5:
                counts[int(r["score"]) - 1] = int(r["n"])
        total = sum(counts)
        average = sum((i + 1) * n for i, n in enumerate(counts)) / total if total else None
        return ScoreDistribution(total=total, average=average, counts=counts)

    return await ctx.respond("score-distribution", {}, compute)


@router.get(
    "/{review_id}",
    response_model=ReviewDetail,
    summary="Review detail",
    responses=problem_responses(401, 403, 404),
)
async def review_detail(
    review_id: int,
    principal: Principal = Depends(require_permission(Permission.REVIEWS_SEARCH)),  # noqa: B008
    session: AsyncSession = Depends(get_scoped_db),
) -> ReviewDetail:
    """One review. A review outside the caller scope returns 404, exactly like a missing one."""
    rows = await fetch(
        session,
        "SELECT c.chunk_id AS id, r.title, c.text, c.score, c.language, c.state, c.category, "
        "c.seller_id, c.created_at, s.label AS sentiment, s.score AS sentiment_score, "
        "t.label_en AS topic FROM rag.review_chunks c "
        "JOIN core.fact_reviews r ON r.review_key = c.review_key "
        "LEFT JOIN rag.review_sentiment s ON s.chunk_id = c.chunk_id "
        "LEFT JOIN rag.review_topic_assignments a ON a.chunk_id = c.chunk_id "
        "LEFT JOIN rag.review_topics t ON t.topic_id = a.topic_id WHERE c.chunk_id = :id",
        {"id": review_id},
    )
    if not rows:
        raise ProblemError(404, "review-not-found", "Review not found")
    row = rows[0]
    row["state"] = (row["state"] or "").strip() or None
    return ReviewDetail(**row)


def get_translator(request: Request) -> Translator:
    translator: Translator = request.app.state.translator
    return translator


@router.post(
    "/{review_id}/translate",
    response_model=Translation,
    summary="Machine translation of a review",
    responses=problem_responses(401, 403, 404, 429, 503),
)
async def translate_review(
    review_id: int,
    request: Request,
    body: TranslationRequest | None = None,
    principal: Principal = Depends(require_permission(Permission.REVIEWS_SEARCH)),  # noqa: B008
    session: AsyncSession = Depends(get_scoped_db),
    translator: Translator = Depends(get_translator),
) -> Translation:
    """Translates the text of one review the caller can see. The result is always labeled as
    machine translated. A per-user rate limit protects the model server."""
    target = (body or TranslationRequest()).target
    wait = request.app.state.translate_limiter.check(str(principal.user_id))
    if wait is not None:
        raise ProblemError(
            429,
            "translation-rate-limited",
            "Too many translations",
            "Try again in a moment.",
            {"Retry-After": str(int(wait) + 1)},
        )
    rows = await fetch(
        session,
        "SELECT chunk_id AS id, text, language FROM rag.review_chunks WHERE chunk_id = :id",
        {"id": review_id},
    )
    if not rows:
        raise ProblemError(404, "review-not-found", "Review not found")
    row = rows[0]
    if row["language"] == target:
        translated = row["text"]
    else:
        try:
            translated = await translator.translate(row["text"], row["language"], target)
        except TranslationUnavailableError as exc:
            raise ProblemError(
                503, "translation-unavailable", "Translation unavailable", str(exc)
            ) from exc
    return Translation(
        review_id=row["id"],
        source_language=row["language"],
        target_language=target,
        text=translated,
        model=getattr(translator, "model", "") or "local model",
    )
