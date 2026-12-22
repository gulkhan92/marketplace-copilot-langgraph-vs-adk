import "@/test/chart-mock";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider, useAuth } from "@/lib/auth";
import { TooltipProvider } from "@/components/ui/tooltip";
import { mockFetch, renderRoute, type Routes } from "@/test/render";
import { Delta, KpiCard } from "./components/KpiCard";
import { SellerTable } from "./components/SellerTable";
import { Highlighted } from "./components/ReviewCard";
import { SessionGuard } from "./components/SessionGuard";
import type { FilterOptions, Kpi, SellerRow } from "./types";

const metric = (name: string, label: string, format = "currency_brl") => ({ name, label, format, description: `${label} definition.`, tooltip: "", assumption: false });
const cmp = (value: number, delta: number | null, pct: number | null) => ({ value, delta, delta_pct: pct, period: { date_from: "2017-01-01", date_to: "2017-06-30" } });
const KPI: Kpi = {
  metric: metric("gmv", "GMV"),
  available: true,
  reason: null,
  value: 1_250_000,
  previous_period: cmp(1_000_000, 250_000, 0.25),
  previous_year: cmp(1_300_000, -50_000, -0.0385),
  sparkline: [{ period: "2018-01-01", value: 1 }, { period: "2018-02-01", value: 3 }, { period: "2018-03-01", value: 2 }],
};
const OPTIONS: FilterOptions = {
  states: [{ code: "SP", name: "Sao Paulo", region: "Southeast" }, { code: "RJ", name: "Rio de Janeiro", region: "Southeast" }],
  categories: [{ name: "health_beauty", items: 900 }, { name: "toys", items: 400 }],
  sellers: ["s-aaaa1111", "s-bbbb2222"],
  payment_types: ["credit_card"],
  order_statuses: ["delivered"],
  date_bounds: { date_from: "2016-09-04", date_to: "2018-10-17" },
  default_range: { date_from: "2017-01-05", date_to: "2018-08-08" },
  grains: ["month"],
  compare_modes: ["none", "previous_period", "previous_year"],
  metrics: [],
  commission_rate_default: 0.1,
};
const user = (role: string, permissions: string[], seller_id: string | null = null) => ({ user_id: "u1", email: `${role}@example.com`, display_name: `Demo ${role}`, role, seller_id, permissions });
const session = (role: string, permissions: string[], seller_id: string | null = null): Routes => ({
  "/api/v1/auth/refresh": () => ({ body: { access_token: "tok", expires_in: 900 } }),
  "/api/v1/auth/me": () => ({ body: user(role, permissions, seller_id) }),
  "/api/v1/meta/filters": () => ({ body: OPTIONS }),
  "/api/v1/me/saved-views*": () => ({ body: { views: [] } }),
});
const ALL = ["analytics:read", "reviews:search", "data:export"];

const renderTip = (ui: React.ReactElement) => render(<TooltipProvider>{ui}</TooltipProvider>);

describe("KPI card", () => {
  it("shows the value, both changes with arrows and signs, the definition and a described sparkline", async () => {
    renderTip(<KpiCard kpi={KPI} grain="month" />);
    expect(screen.getByTestId("kpi-value")).toHaveTextContent("R$1.3M");
    expect(screen.getByText("+25.0%")).toBeInTheDocument();
    expect(screen.getByText("−3.9%")).toBeInTheDocument();
    expect(screen.getAllByText(/^(up|down)$/)).toHaveLength(2); // direction is also in text, not only color
    expect(screen.getByRole("img", { name: /GMV by month, from R\$1 in Jan 2018 to R\$2 in Mar 2018/ })).toBeInTheDocument();
    await userEvent.hover(screen.getByRole("button", { name: "Definition of GMV" }));
    expect(await screen.findAllByText("GMV definition.")).not.toHaveLength(0);
  });
  it("treats a decrease as good for metrics where lower is better", () => {
    const k: Kpi = { ...KPI, metric: metric("delivery_days", "Delivery time", "decimal_1"), previous_period: cmp(18, -1.2, -0.066), previous_year: null };
    renderTip(<KpiCard kpi={k} grain="month" />);
    expect(screen.getByText("−6.6%").parentElement).toHaveClass("text-success");
    expect(screen.getByText(/vs previous year/).parentElement).toHaveTextContent("\u2014");
  });
  it("explains a metric that cannot be computed instead of showing a number", () => {
    renderTip(<KpiCard kpi={{ ...KPI, available: false, value: null, reason: "Not available for seller filters." }} grain="month" />);
    expect(screen.getByText("Not available for seller filters.")).toBeInTheDocument();
    expect(screen.queryByTestId("kpi-value")).toBeNull();
  });
  it("marks an unchanged value as flat", () => {
    render(<Delta comparison={cmp(1, 0, 0)} format="decimal_2" label="vs previous year" />);
    expect(screen.getByText("unchanged")).toBeInTheDocument();
  });
});

describe("seller leaderboard", () => {
  const sellers: SellerRow[] = Array.from({ length: 60 }, (_, i) => ({
    seller_id: `seller-${String(i).padStart(3, "0")}-xxxxxxxxxxxxxx`,
    gmv: 1000 - i * 10,
    orders: 100 - i,
    on_time_rate: i === 5 ? null : 0.9,
    avg_review_score: 4 - i / 100,
    share: 0.01,
    trend: [1, 2, 3],
  }));
  const ids = () => within(screen.getByRole("table", { name: "Seller leaderboard" })).queryAllByRole("button", { name: /Open details/ });
  it("pages, sorts, filters and opens a seller", async () => {
    const onOpen = vi.fn();
    render(<SellerTable sellers={sellers} onOpen={onOpen} />);
    expect(screen.getByText("60 sellers")).toBeInTheDocument();
    expect(ids().length).toBeGreaterThan(0);
    expect(screen.getByText("Page 1 of 3")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getByText("Page 2 of 3")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Rows per page"), "50");
    expect(screen.getByText("Page 1 of 2")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^GMV$/ }));
    expect(screen.getByRole("columnheader", { name: /^GMV$/ })).toHaveAttribute("aria-sort", "descending");
    await userEvent.click(screen.getByRole("button", { name: /^GMV$/ }));
    expect(screen.getByRole("columnheader", { name: /^GMV$/ })).toHaveAttribute("aria-sort", "ascending");
    await userEvent.type(screen.getByLabelText("Filter sellers by id"), "seller-007");
    expect(screen.getByText("1 sellers match")).toBeInTheDocument();
    await userEvent.click(ids()[0]!);
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ seller_id: expect.stringContaining("seller-007") }));
    await userEvent.clear(screen.getByLabelText("Filter sellers by id"));
    await userEvent.type(screen.getByLabelText("Filter sellers by id"), "zzz");
    expect(screen.getByText("No seller matches this filter.")).toBeInTheDocument();
  });
  it("puts sellers without a value last whichever way the column is sorted", async () => {
    render(<SellerTable sellers={sellers.slice(0, 8)} onOpen={() => undefined} />);
    await userEvent.click(screen.getByRole("button", { name: "On time" }));
    await userEvent.click(screen.getByRole("button", { name: "On time" }));
    expect(ids().at(-1)).toHaveAttribute("aria-label", expect.stringContaining("seller-005"));
  });
});

describe("review highlighting", () => {
  it("marks the matched words and never inserts markup", () => {
    const { container } = render(<Highlighted text={"A ⟦entrega⟧ <b>atrasou</b> ⟦muito⟧"} />);
    expect([...container.querySelectorAll("mark")].map((m) => m.textContent)).toEqual(["entrega", "muito"]);
    expect(container.querySelector("b")).toBeNull();
    expect(container.textContent).toContain("<b>atrasou</b>");
  });
});

describe("session handling", () => {
  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
  afterEach(() => vi.useRealTimers());
  function Probe() {
    const { api, user, sessionEnded, restore } = useAuth();
    return (
      <div>
        <button onClick={restore}>restore</button>
        <button onClick={() => void api("/api/v1/data").catch(() => undefined)}>call</button>
        <p data-testid="state">{user ? "in" : "out"}:{String(sessionEnded)}</p>
      </div>
    );
  }
  const mount = () =>
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <AuthProvider>
            <Probe />
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

  it("renews the access token before it expires and retries a request that got a 401 once", async () => {
    let refreshes = 0;
    let dataCalls = 0;
    const { calls } = mockFetch({
      "/api/v1/auth/refresh": () => ({ body: { access_token: `tok-${++refreshes}`, expires_in: 120 } }),
      "/api/v1/auth/me": () => ({ body: user("analyst", ALL) }),
      "/api/v1/data": (init) => (++dataCalls === 1 ? { status: 401, body: { title: "Unauthorized" } } : { body: { ok: true, auth: (init!.headers as Headers).get("Authorization") } }),
    });
    mount();
    fireEvent.click(screen.getByText("restore"));
    await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("in:false"));
    expect(refreshes).toBe(1);
    await act(async () => void vi.advanceTimersByTime(61_000)); // 120 s lifetime, renewed 60 s early
    await waitFor(() => expect(refreshes).toBe(2));
    fireEvent.click(screen.getByText("call"));
    await waitFor(() => expect(refreshes).toBe(3)); // the 401 triggers one silent refresh
    await waitFor(() => expect(dataCalls).toBe(2));
    expect((calls.filter((c) => c.url === "/api/v1/data").at(-1)!.init!.headers as Headers).get("Authorization")).toBe("Bearer tok-3");
  });

  it("ends the session when the API refuses to renew it", async () => {
    let refreshes = 0;
    mockFetch({
      "/api/v1/auth/refresh": () => (++refreshes === 1 ? { body: { access_token: "t", expires_in: 90 } } : { status: 401, body: { title: "Unauthorized" } }),
      "/api/v1/auth/me": () => ({ body: user("analyst", ALL) }),
    });
    mount();
    fireEvent.click(screen.getByText("restore"));
    await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("in:false"));
    await act(async () => void vi.advanceTimersByTime(31_000));
    await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("out:true"));
  });

  it("warns after inactivity, counts down and offers to stay signed in", async () => {
    let refreshes = 0;
    mockFetch({
      "/api/v1/auth/refresh": () => ({ body: { access_token: `t${++refreshes}`, expires_in: 900 } }),
      "/api/v1/auth/me": () => ({ body: user("analyst", ALL) }),
    });
    function Wrapper() {
      const { restore } = useAuth();
      return (
        <>
          <button onClick={restore}>restore</button>
          <SessionGuard idleMs={5_000} graceSeconds={3} />
        </>
      );
    }
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <AuthProvider>
            <Wrapper />
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByText("restore"));
    await waitFor(() => expect(refreshes).toBe(1));
    await act(async () => void vi.advanceTimersByTime(5_100));
    const dialog = await screen.findByRole("dialog", { name: "Still there?" });
    expect(dialog).toHaveTextContent("3 seconds");
    await act(async () => void vi.advanceTimersByTime(1_100));
    expect(dialog).toHaveTextContent("2 seconds");
    fireEvent.click(screen.getByRole("button", { name: "Stay signed in" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(refreshes).toBe(2);
  });
});

describe("application routes", () => {
  it("sends a visitor without a session to the login page and remembers where they were going", async () => {
    mockFetch();
    const { router } = renderRoute("/app/revenue?preset=year");
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(router.state.location.search).toBe("?next=%2Fapp%2Frevenue%3Fpreset%3Dyear");
  });

  it("shows the 403 state for review search to a viewer and hides the link", async () => {
    mockFetch(session("viewer", ["analytics:read"]));
    renderRoute("/app/reviews");
    expect(await screen.findByRole("heading", { level: 1, name: "You do not have access to this page" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Reviews" })).toBeNull();
    expect(screen.getByRole("link", { name: "Revenue" })).toBeInTheDocument();
  });

  it("shows an in-app 404", async () => {
    mockFetch(session("analyst", ALL));
    renderRoute("/app/nope");
    expect(await screen.findByRole("heading", { level: 1, name: "This page does not exist" })).toBeInTheDocument();
  });

  it("renders KPIs from the API, skeletons first, and empty and error states for charts", async () => {
    mockFetch({
      ...session("analyst", ALL),
      "/api/v1/analytics/kpis*": () => ({ body: { period: { date_from: "2017-01-05", date_to: "2018-08-08" }, grain: "month", kpis: [KPI] } }),
      "/api/v1/analytics/revenue/timeseries*": () => ({ body: { metric: KPI.metric, grain: "month", period: OPTIONS.default_range, compare: "none", moving_average_window: 3, total: 0, comparison_total: null, points: [{ period: "2018-01-01", value: 0, moving_average: null, comparison: null }] } }),
      "/api/v1/analytics/revenue/by-state*": () => ({ status: 500, body: { title: "Server error", detail: "boom" } }),
      "/api/v1/analytics/revenue/by-category*": () => ({ body: { metric: KPI.metric, dimension: "category", period: OPTIONS.default_range, total: 5, rows: [{ key: "toys", label: "toys", value: 5, share: 1, orders: 1, extra: {} }] } }),
      "/api/v1/analytics/orders/funnel*": () => ({ body: { period: OPTIONS.default_range, total_orders: 10, stages: [{ stage: "purchased", orders: 10, share: 1 }], by_status: {}, cancellation_rate: 0.1, note: "Stages are derived." } }),
    });
    renderRoute("/app");
    expect((await screen.findAllByRole("status", { name: "Loading metric" })).length).toBeGreaterThan(0);
    expect(await screen.findByTestId("kpi-card")).toHaveAttribute("data-metric", "gmv");
    expect(await screen.findByText("No data for the selected filters.")).toBeInTheDocument();
    expect(await screen.findByText("This chart could not be loaded.")).toBeInTheDocument();
    expect(screen.getByText("Server error".length ? /boom|Server error|failed/ : "")).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: /Bar chart of GMV for the top 1 categories/ })).toBeInTheDocument();
    expect(screen.getByTestId("range-text")).toHaveTextContent("Jan 5, 2017 – Aug 8, 2018");
  });
});
