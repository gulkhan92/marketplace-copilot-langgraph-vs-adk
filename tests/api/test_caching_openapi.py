"""Caching never crosses seller scopes, conditional requests, OpenAPI completeness."""

from __future__ import annotations

import pytest
from marketplace_api.analytics.cache import ResponseCache

from .conftest import bearer, get_json, token_for

pytestmark = pytest.mark.db
KPIS = "/api/v1/analytics/kpis"


async def test_second_request_is_served_from_the_cache(client) -> None:
    headers = bearer(await token_for(client, "analyst"))
    first = await client.get(KPIS, headers=headers)
    second = await client.get(KPIS, headers=headers)
    assert (first.headers["x-cache"], second.headers["x-cache"]) == ("miss", "hit")
    assert first.content == second.content and first.headers["etag"] == second.headers["etag"]
    assert first.headers["cache-control"] == "private, no-cache"


async def test_conditional_request_returns_304(client) -> None:
    headers = bearer(await token_for(client, "analyst"))
    first = await client.get(KPIS, headers=headers)
    cached = await client.get(KPIS, headers={**headers, "If-None-Match": first.headers["etag"]})
    assert cached.status_code == 304 and cached.content == b""
    stale = await client.get(KPIS, headers={**headers, "If-None-Match": 'W/"other"'})
    assert stale.status_code == 200


async def test_filters_are_part_of_the_cache_key(client) -> None:
    headers = bearer(await token_for(client, "analyst"))
    full = await client.get(KPIS, headers=headers)
    sp = await client.get(KPIS, headers=headers, params={"state": "SP"})
    assert sp.headers["x-cache"] == "miss" and sp.content != full.content
    sp_lower = await client.get(KPIS, headers=headers, params={"state": "sp"})
    assert sp_lower.headers["x-cache"] == "hit"  # normalized before keying


async def test_cache_entries_are_never_shared_across_seller_scopes(client) -> None:
    a = bearer(await token_for(client, "seller"))
    b = bearer(await token_for(client, "seller_b"))
    admin = bearer(await token_for(client, "analyst"))
    first = await client.get(KPIS, headers=a)
    other = await client.get(KPIS, headers=b)
    full = await client.get(KPIS, headers=admin)
    assert other.headers["x-cache"] == "miss" and full.headers["x-cache"] == "miss"
    assert len({first.content, other.content, full.content}) == 3
    again = await client.get(KPIS, headers=a)
    assert again.headers["x-cache"] == "hit" and again.content == first.content


async def test_roles_without_row_restrictions_share_entries(client) -> None:
    analyst = bearer(await token_for(client, "analyst"))
    viewer = bearer(await token_for(client, "viewer"))
    await client.get(KPIS, headers=analyst)
    assert (await client.get(KPIS, headers=viewer)).headers["x-cache"] == "hit"


async def test_authorization_is_checked_before_the_cache(client) -> None:
    analyst = bearer(await token_for(client, "analyst"))
    await client.get(
        "/api/v1/reviews/search", headers=analyst, params={"q": "produto", "mode": "keyword"}
    )
    viewer = bearer(await token_for(client, "viewer"))
    denied = await client.get(
        "/api/v1/reviews/search", headers=viewer, params={"q": "produto", "mode": "keyword"}
    )
    assert denied.status_code == 403
    assert (await client.get(KPIS)).status_code == 401


async def test_cache_expiry_and_bound() -> None:
    now = [0.0]
    cache = ResponseCache(max_entries=2, clock=lambda: now[0])
    cache.put("a", b"1", ttl=10)
    cache.put("b", b"2", ttl=10)
    cache.put("c", b"3", ttl=10)
    assert len(cache) == 2 and cache.get("a") is None
    now[0] = 11
    assert cache.get("b") is None
    cache.put("zero", b"x", ttl=0)
    assert cache.get("zero") is None


async def test_ttl_zero_disables_caching(make_client) -> None:
    client = await make_client(analytics_cache_ttl_seconds=0)
    headers = bearer(await token_for(client, "analyst"))
    await client.get(KPIS, headers=headers)
    assert (await client.get(KPIS, headers=headers)).headers["x-cache"] == "miss"


async def test_openapi_documents_every_endpoint_with_examples(client) -> None:
    schema = (await client.get("/openapi.json")).json()
    components = schema["components"]["schemas"]
    missing: list[str] = []
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            assert operation.get("summary"), (method, path)
            assert operation.get("tags"), (method, path)
            ok = operation["responses"].get("200") or operation["responses"].get("201")
            if ok is None:
                continue  # 204 responses
            content = ok.get("content", {})
            if "application/json" not in content:
                assert (
                    path.endswith(".csv") or "csv" in str(content) or "text/event-stream" in content
                ), path
                continue
            ref = content["application/json"]["schema"]
            if "$ref" in ref:
                model = components[ref["$ref"].rsplit("/", 1)[-1]]
            elif ref.get("type") == "array":
                model = components[ref["items"]["$ref"].rsplit("/", 1)[-1]]
            else:
                model = ref
            if not (model.get("examples") or model.get("example")):
                missing.append(f"{method.upper()} {path}")
    assert not missing, missing
    documented = {
        "/api/v1/analytics/kpis",
        "/api/v1/analytics/revenue/timeseries",
        "/api/v1/analytics/revenue/by-category",
        "/api/v1/analytics/revenue/by-state",
        "/api/v1/analytics/revenue/by-payment",
        "/api/v1/analytics/revenue/installments",
        "/api/v1/analytics/orders/funnel",
        "/api/v1/analytics/orders/heatmap",
        "/api/v1/analytics/customers/cohorts",
        "/api/v1/analytics/customers/new-vs-repeat",
        "/api/v1/analytics/delivery/summary",
        "/api/v1/analytics/delivery/distribution",
        "/api/v1/analytics/delivery/by-state",
        "/api/v1/analytics/sellers/top",
        "/api/v1/analytics/sellers/pareto",
        "/api/v1/analytics/forecast",
        "/api/v1/reviews/search",
        "/api/v1/reviews/topics",
        "/api/v1/reviews/sentiment-trend",
        "/api/v1/reviews/{review_id}",
        "/api/v1/public/stats",
        "/api/v1/meta/filters",
        "/api/v1/exports/metrics.csv",
        "/api/v1/exports/reviews.csv",
    }
    assert documented <= set(schema["paths"])


async def test_response_bodies_validate_against_the_models(client) -> None:
    token = await token_for(client, "analyst")
    from marketplace_api.analytics.models import KpiResponse, TimeseriesResponse

    KpiResponse.model_validate(await get_json(client, KPIS, token))
    TimeseriesResponse.model_validate(
        await get_json(client, "/api/v1/analytics/revenue/timeseries", token)
    )
