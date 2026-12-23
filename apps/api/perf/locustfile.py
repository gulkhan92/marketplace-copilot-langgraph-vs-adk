"""Load test of the dashboard endpoints (Locust, free and open source).

Simulated people sign in once and then browse the way the application does: the overview KPIs,
revenue, delivery, sellers and review pages with a few filter combinations, plus review search
and the copilot status check. The copilot itself is not loaded: it is limited by the one local
model server, not by the API (see docs/PERFORMANCE.md).

Run against an API on the performance database (see docs/PERFORMANCE.md for the full recipe):

    locust -f apps/api/perf/locustfile.py --headless -H http://127.0.0.1:8000 \\
        --users 20 --spawn-rate 5 --run-time 60s --csv load

Credentials come from DEMO_ANALYST_PASSWORD and DEMO_SELLER_PASSWORD (the demo seed).
"""

from __future__ import annotations

import os
import random

from locust import HttpUser, between, events, task

A = "/api/v1/analytics"
R = "/api/v1/reviews"
VARIANTS: list[dict[str, str]] = [
    {},
    {"state": "SP"},
    {"date_from": "2017-06-01", "date_to": "2018-06-30"},
    {"category": "category_3", "compare": "previous_year"},
]
# Two views accept only date and state filters (the API answers 422 to the rest).
NARROW_VARIANTS: list[dict[str, str]] = VARIANTS[:3]
SEARCHES = ["entrega atrasou", "produto de qualidade", "chegou quebrado", "recomendo"]
P95_BUDGET_MS = float(os.environ.get("LOADTEST_P95_BUDGET_MS", "300"))
# Pause between page loads, in seconds. Set both to 0 for a saturation run (capacity, not latency
# of a realistic crowd).
THINK_MIN = float(os.environ.get("LOADTEST_THINK_MIN", "0.5"))
THINK_MAX = float(os.environ.get("LOADTEST_THINK_MAX", "2.0"))


class Browsing(HttpUser):
    """Signs in as the role of the subclass, then repeats weighted page loads."""

    abstract = True
    wait_time = between(THINK_MIN, THINK_MAX)
    email = ""
    password_variable = ""

    def on_start(self) -> None:
        password = os.environ.get(self.password_variable, "")
        with self.client.post(
            "/api/v1/auth/login",
            json={"email": self.email, "password": password},
            name="POST /auth/login",
            catch_response=True,
        ) as response:
            if response.status_code != 200:
                response.failure(f"login failed: {response.status_code}")
                self.environment.runner.quit()
                return
            self.headers = {"Authorization": f"Bearer {response.json()['access_token']}"}

    def get(self, path: str, **params: str) -> None:
        self.client.get(path, params=params or None, headers=self.headers, name=f"GET {path}")

    def variant(self) -> dict[str, str]:
        return random.choice(VARIANTS)

    def narrow_variant(self) -> dict[str, str]:
        return random.choice(NARROW_VARIANTS)

    @task(5)
    def kpis(self) -> None:
        self.get(f"{A}/kpis", **self.variant())

    @task(4)
    def revenue_timeseries(self) -> None:
        self.get(f"{A}/revenue/timeseries", grain="month", **self.variant())

    @task(3)
    def revenue_by_category(self) -> None:
        self.get(f"{A}/revenue/by-category", **self.variant())

    @task(2)
    def revenue_by_state(self) -> None:
        self.get(f"{A}/revenue/by-state", **self.variant())

    @task(2)
    def delivery(self) -> None:
        self.get(f"{A}/delivery/summary", **self.variant())

    @task(2)
    def sellers(self) -> None:
        self.get(f"{A}/sellers/top", **self.narrow_variant())

    @task(2)
    def customers(self) -> None:
        self.get(f"{A}/customers/new-vs-repeat", **self.narrow_variant())

    @task(1)
    def filters(self) -> None:
        self.get("/api/v1/meta/filters")

    @task(1)
    def review_topics(self) -> None:
        self.get(f"{R}/topics", **self.variant())

    @task(2)
    def review_search(self) -> None:
        self.get(f"{R}/search", q=random.choice(SEARCHES), mode="keyword")

    @task(1)
    def copilot_status(self) -> None:
        self.get("/api/v1/copilot/status")


class Analyst(Browsing):
    weight = 7
    email = "analyst@example.com"
    password_variable = "DEMO_ANALYST_PASSWORD"


class Seller(Browsing):
    weight = 3
    email = "seller@example.com"
    password_variable = "DEMO_SELLER_PASSWORD"


@events.quitting.add_listener
def check_budget(environment, **_kwargs) -> None:  # noqa: ANN001, ANN003
    """Fails the run (exit code 1) on any failed request or a p95 above the budget."""
    total = environment.stats.total
    if total.num_requests and total.num_failures:
        environment.process_exit_code = 1
        return
    worst = max(
        (s.get_response_time_percentile(0.95) for s in environment.stats.entries.values()),
        default=0,
    )
    if worst > P95_BUDGET_MS:
        print(f"p95 {worst:.0f} ms exceeds the budget of {P95_BUDGET_MS:.0f} ms")
        environment.process_exit_code = 1
