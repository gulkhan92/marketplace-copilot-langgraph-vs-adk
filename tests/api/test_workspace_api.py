"""Endpoints added for the application dashboards: saved views, delivery insights, seller
trends and review translation."""

from __future__ import annotations

import pytest
from expected import Expected
from marketplace_api.analytics.translate import TranslationUnavailableError

from .conftest import bearer, get_json, token_for

pytestmark = pytest.mark.db
A = "/api/v1/analytics"
V = "/api/v1/me/saved-views"
R = "/api/v1/reviews"


@pytest.fixture
def expected(synthetic_dir) -> Expected:
    return Expected(synthetic_dir)


@pytest.fixture
async def analyst(client) -> str:
    return await token_for(client, "analyst")


# --- saved views ---------------------------------------------------------------------------------
VIEW = {
    "name": "Sao Paulo quarter",
    "page": "overview",
    "filters": {"preset": "quarter", "state": ["SP"], "compare": "previous_period"},
}


async def test_saved_views_are_created_listed_and_deleted(client, analyst) -> None:
    created = await client.post(V, headers=bearer(analyst), json=VIEW)
    assert created.status_code == 201
    view = created.json()
    assert view["filters"] == VIEW["filters"] and view["page"] == "overview"
    listed = await get_json(client, V, analyst)
    assert view["view_id"] in [v["view_id"] for v in listed["views"]]
    other_page = await get_json(client, V, analyst, page="revenue")
    assert view["view_id"] not in [v["view_id"] for v in other_page["views"]]
    gone = await client.delete(f"{V}/{view['view_id']}", headers=bearer(analyst))
    assert gone.status_code == 204
    again = await client.delete(f"{V}/{view['view_id']}", headers=bearer(analyst))
    assert again.status_code == 404


async def test_a_view_belongs_to_its_owner(client, analyst) -> None:
    view = (await client.post(V, headers=bearer(analyst), json=VIEW)).json()
    admin = await token_for(client, "admin")
    assert view["view_id"] not in [
        v["view_id"] for v in (await get_json(client, V, admin))["views"]
    ]
    stolen = await client.delete(f"{V}/{view['view_id']}", headers=bearer(admin))
    assert stolen.status_code == 404
    still = await get_json(client, V, analyst)
    assert view["view_id"] in [v["view_id"] for v in still["views"]]
    await client.delete(f"{V}/{view['view_id']}", headers=bearer(analyst))


@pytest.mark.parametrize(
    "change",
    [
        {"name": " "},
        {"page": "admin"},
        {"filters": {"sql": "x"}},
        {"filters": {"state": ["SP"] * 51}},
        {"filters": {"state": [1]}},
        {"filters": {"category": ["x" * 81]}},
        {"extra": 1},
    ],
)
async def test_an_invalid_saved_view_is_rejected(client, analyst, change) -> None:
    response = await client.post(V, headers=bearer(analyst), json=VIEW | change)
    assert response.status_code == 422


async def test_saved_views_need_a_token_and_are_capped(client, analyst) -> None:
    assert (await client.get(V)).status_code == 401
    ids = []
    for i in range(50):
        r = await client.post(V, headers=bearer(analyst), json=VIEW | {"name": f"v{i}"})
        assert r.status_code == 201
        ids.append(r.json()["view_id"])
    over = await client.post(V, headers=bearer(analyst), json=VIEW)
    assert over.status_code == 409 and over.json()["type"].endswith("saved-view-limit")
    for view_id in ids:
        await client.delete(f"{V}/{view_id}", headers=bearer(analyst))


# --- delivery insights ---------------------------------------------------------------------------
async def test_delivery_insights_match_an_independent_calculation(
    client, analyst, expected
) -> None:
    body = await get_json(client, f"{A}/delivery/insights", analyst)
    done = expected.orders[
        (expected.orders["order_status"] == "delivered")
        & expected.orders["order_delivered_customer_date"].notna()
    ]
    gap = (
        done["order_delivered_customer_date"].dt.normalize()
        - done["order_estimated_delivery_date"].dt.normalize()
    ).dt.days
    assert body["orders"] == len(done) == sum(b["orders"] for b in body["gap_bins"])
    assert body["mean_gap_days"] == pytest.approx(float(gap.mean()), abs=0.01)
    assert body["median_gap_days"] == pytest.approx(float(gap.median()), abs=0.05)
    buckets = {b["key"]: b for b in body["review_impact"]}
    assert sum(b["orders"] for b in buckets.values()) == len(done)
    assert buckets["late_8plus"]["orders"] == int((gap >= 8).sum())
    assert buckets["on_day"]["orders"] == int((gap == 0).sum())
    reviews = (
        expected.reviews.groupby("order_id")["review_score"].mean().rename("score").reset_index()
    )
    merged = done.assign(gap=gap.values).merge(reviews, on="order_id", how="left")
    late = merged[(merged["gap"] >= 1) & (merged["gap"] <= 3)]
    assert buckets["late_1_3"]["reviewed_orders"] == int(late["score"].notna().sum())
    if late["score"].notna().any():
        assert buckets["late_1_3"]["avg_review_score"] == pytest.approx(
            float(late["score"].mean()), abs=0.01
        )
    for row in body["state_spread"]:
        assert row["orders"] >= 20 and row["p05"] <= row["q1"] <= row["median"] <= row["q3"]
        assert row["q3"] <= row["p95"]


async def test_delivery_insights_respect_filters_and_seller_scope(client, analyst) -> None:
    everyone = await get_json(client, f"{A}/delivery/insights", analyst)
    one_state = await get_json(client, f"{A}/delivery/insights", analyst, state="SP")
    assert 0 < one_state["orders"] < everyone["orders"]
    seller = await token_for(client, "seller")
    own = await get_json(client, f"{A}/delivery/insights", seller)
    assert own["orders"] < everyone["orders"]


# --- seller trend --------------------------------------------------------------------------------
async def test_top_sellers_can_include_a_trend(client, analyst) -> None:
    plain = await get_json(client, f"{A}/sellers/top", analyst, limit=3)
    assert all(s["trend"] == [] for s in plain["sellers"])
    body = await get_json(client, f"{A}/sellers/top", analyst, limit=3, with_trend=True)
    lengths = {len(s["trend"]) for s in body["sellers"]}
    assert len(lengths) == 1 and lengths.pop() > 1
    for seller in body["sellers"]:
        assert sum(seller["trend"]) == pytest.approx(seller["gmv"], rel=1e-6)


# --- translation ---------------------------------------------------------------------------------
class FakeTranslator:
    model = "fake-model"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, str, str]] = []

    async def translate(self, text: str, source: str, target: str) -> str:
        self.calls.append((text, source, target))
        if self.fail:
            raise TranslationUnavailableError("The translation model is not available.")
        return f"[{target}] {text}"


async def first_review(client, token) -> dict:
    hits = await get_json(client, f"{R}/search", token, q="produto", mode="keyword", page_size=5)
    return hits["results"][0]


async def test_a_review_translation_is_labeled_and_cached_nowhere(make_client) -> None:
    client = await make_client()
    fake = FakeTranslator()
    client.app.state.translator = fake
    token = await token_for(client, "analyst")
    review = await first_review(client, token)
    response = await client.post(f"{R}/{review['id']}/translate", headers=bearer(token))
    assert response.status_code == 200
    body = response.json()
    assert body["machine_translated"] is True and body["model"] == "fake-model"
    assert body["target_language"] == "en" and body["text"].startswith("[en] ")
    assert fake.calls[0][1] == review["language"]


async def test_translation_errors_are_reported_not_hidden(make_client) -> None:
    client = await make_client()
    client.app.state.translator = FakeTranslator(fail=True)
    token = await token_for(client, "analyst")
    review = await first_review(client, token)
    response = await client.post(f"{R}/{review['id']}/translate", headers=bearer(token))
    assert response.status_code == 503
    assert response.json()["type"].endswith("translation-unavailable")
    missing = await client.post(f"{R}/99999999/translate", headers=bearer(token))
    assert missing.status_code == 404


async def test_translation_needs_the_reviews_permission_and_is_rate_limited(make_client) -> None:
    client = await make_client(translate_rate_per_minute=2)
    client.app.state.translator = FakeTranslator()
    viewer = await token_for(client, "viewer")
    assert (await client.post(f"{R}/1/translate", headers=bearer(viewer))).status_code == 403
    assert (await client.post(f"{R}/1/translate")).status_code == 401
    token = await token_for(client, "analyst")
    review = await first_review(client, token)
    statuses = [
        (await client.post(f"{R}/{review['id']}/translate", headers=bearer(token))).status_code
        for _ in range(3)
    ]
    assert statuses == [200, 200, 429]


async def test_a_seller_cannot_translate_another_sellers_review(make_client) -> None:
    client = await make_client()
    fake = FakeTranslator()
    client.app.state.translator = fake
    analyst = await token_for(client, "analyst")
    seller = await token_for(client, "seller")
    own_ids = {
        h["id"]
        for h in (
            await get_json(client, f"{R}/search", seller, q="produto", mode="keyword", page_size=50)
        )["results"]
    }
    everyone = (
        await get_json(client, f"{R}/search", analyst, q="produto", mode="keyword", page_size=50)
    )["results"]
    foreign = [h["id"] for h in everyone if h["id"] not in own_ids]
    assert foreign, "the synthetic data has reviews of other sellers"
    response = await client.post(f"{R}/{foreign[0]}/translate", headers=bearer(seller))
    assert response.status_code == 404 and not fake.calls


# --- customer views ------------------------------------------------------------------------------
async def test_orders_per_customer_distribution(client, analyst, expected) -> None:
    body = await get_json(client, f"{A}/customers/orders-distribution", analyst)
    valid = expected.orders[expected.orders["order_id"].isin(expected.valid_ids)].merge(
        expected.customers, on="customer_id"
    )
    per_customer = valid.groupby("customer_unique_id").size()
    assert body["customers"] == len(per_customer)
    assert body["bins"][0]["customers"] == int((per_customer == 1).sum())
    assert body["bins"][-1]["customers"] == int((per_customer >= 5).sum())
    assert sum(b["customers"] for b in body["bins"]) == body["customers"]
    assert body["repeat_customers"] == int((per_customer > 1).sum())


async def test_customers_by_state(client, analyst, expected) -> None:
    body = await get_json(client, f"{A}/customers/by-state", analyst)
    assert body["rows"] and all(r["value"] > 0 for r in body["rows"])
    assert sum(r["value"] for r in body["rows"]) == body["total"]


async def test_review_score_distribution(client, analyst, expected) -> None:
    body = await get_json(client, f"{R}/score-distribution", analyst)
    assert len(body["counts"]) == 5 and body["total"] == sum(body["counts"]) > 0
    assert 1 <= body["average"] <= 5
    seller = await token_for(client, "seller")
    own = await get_json(client, f"{R}/score-distribution", seller)
    assert own["total"] < body["total"]
    viewer = await token_for(client, "viewer")
    assert (await client.get(f"{R}/score-distribution", headers=bearer(viewer))).status_code == 200
