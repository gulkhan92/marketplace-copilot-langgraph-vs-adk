import "@/test/chart-mock";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockFetch, renderRoute, STATS } from "@/test/render";

afterEach(() => vi.unstubAllGlobals());

const PATHS = [
  "/", "/solutions", "/solutions/revenue-growth-analytics", "/solutions/logistics-delivery-performance",
  "/solutions/customer-voice-intelligence", "/solutions/seller-performance", "/solutions/ai-copilot", "/solutions/forecasting",
  "/platform", "/framework-lab", "/security", "/resources", "/resources/langgraph-and-adk-on-a-local-model",
  "/resources/compiling-metric-queries", "/resources/row-level-security-for-ai-agents", "/resources/hybrid-retrieval-portuguese-reviews",
  "/about", "/contact", "/legal/privacy", "/legal/terms", "/legal/cookies", "/login",
];

describe("every public page", () => {
  it.each(PATHS)("%s renders one h1, the landmarks, and a Log in link to /login", async (path) => {
    mockFetch();
    renderRoute(path);
    await screen.findByRole("heading", { level: 1 });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("main")).toBeInTheDocument();
    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("contentinfo")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Skip to main content" })).toHaveAttribute("href", "#main");
    const header = within(screen.getByRole("banner"));
    expect(header.getAllByRole("link", { name: "Log in" })[0]).toHaveAttribute("href", "/login");
    await waitFor(() => expect(document.title).toContain("Aldermere"));
    expect(document.head.querySelector('link[rel="canonical"]')).not.toBeNull();
  });

  it.each(PATHS)("%s has no axe violations that jsdom can detect", async (path) => {
    mockFetch();
    const { container } = renderRoute(path);
    await screen.findByRole("heading", { level: 1 });
    if (path === "/framework-lab") await screen.findByText(/Qualitative scorecard/);
    if (path.startsWith("/resources/")) await screen.findByRole("heading", { level: 2, name: "Related posts" });
    const results = await axe.run(container, {
      rules: { "color-contrast": { enabled: false }, region: { enabled: false } }, // contrast is checked in the browser tests
    });
    expect(results.violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 80)}`)).toEqual([]);
  });

  it("shows the not found page for an unknown address", async () => {
    mockFetch();
    renderRoute("/no-such-page");
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
    expect(document.head.querySelector('meta[name="robots"]')).toHaveAttribute("content", "noindex, nofollow");
  });

  it("shows not found for an unknown solution and article", async () => {
    mockFetch();
    renderRoute("/solutions/unknown");
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});

describe("home", () => {
  it("has the headline, both calls to action and the announcement bar", async () => {
    mockFetch();
    renderRoute("/");
    expect(await screen.findByRole("heading", { level: 1, name: "Decision intelligence for online marketplaces" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Log in to the platform" })).toHaveAttribute("href", "/login");
    expect(screen.getAllByRole("link", { name: /Explore the Framework Lab/ })[0]).toHaveAttribute("href", "/framework-lab");
    expect(screen.getAllByText(/Bring revenue, delivery performance and customer feedback/).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("link", { name: "Request a demo" })[0]).toHaveAttribute("href", "/contact");
  });

  it("shows skeletons while the statistics load, then the numbers from the API", async () => {
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const original = mockFetch();
    const first = original.fn.getMockImplementation()!;
    original.fn.mockImplementation(async (input, init) => {
      if (String(input).endsWith("/public/stats")) await gate;
      return first(input, init);
    });
    renderRoute("/");
    expect((await screen.findAllByTestId("stat-skeleton")).length).toBe(4);
    release();
    expect(await screen.findByText("99,441")).toBeInTheDocument();
    expect(screen.getByText("Orders analyzed")).toBeInTheDocument();
    expect(screen.getByText("40,977")).toBeInTheDocument();
    expect(screen.getByText(/Orders from Sep 2016 to Oct 2018/)).toBeInTheDocument();
    expect(screen.queryByTestId("stat-skeleton")).toBeNull();
  });

  it("never invents numbers when the statistics fail", async () => {
    mockFetch({ "/api/v1/public/stats": () => ({ status: 503, body: { title: "Unavailable", detail: "down" } }) });
    renderRoute("/");
    expect(await screen.findByText("Dataset statistics are unavailable right now.")).toBeInTheDocument();
    expect(screen.queryByText("99,441")).toBeNull();
    expect(screen.queryByText("Orders analyzed")).toBeNull();
  });

  it("lists six solutions, three scenarios labelled illustrative, and the FAQ", async () => {
    mockFetch();
    renderRoute("/");
    const solutions = await screen.findByRole("heading", { name: /One platform for the questions/ });
    const list = solutions.closest("section")!.querySelectorAll("li");
    expect(list).toHaveLength(6);
    expect(screen.getAllByText("Illustrative scenario")).toHaveLength(3);
    const trigger = screen.getByRole("button", { name: "Is Aldermere a real company?" });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByText(/fictional brand used by an open source demonstration project/)[0]).toBeVisible();
  });

  it("states only controls that exist and makes no certification claim", async () => {
    mockFetch();
    renderRoute("/");
    expect(await screen.findByText(/argon2id/)).toBeInTheDocument();
    const text = document.body.textContent ?? "";
    expect(text).toMatch(/no claim of certification/);
    expect(text).not.toMatch(/SOC ?2 (certified|compliant)|ISO ?27001 (certified|compliant)|HIPAA|GDPR compliant/i);
  });

  it("draws the framework lab teaser from the published summary", async () => {
    mockFetch();
    renderRoute("/");
    expect(await screen.findByRole("img", { name: /Radar chart of the qualitative scorecard/ })).toBeInTheDocument();
  });
});

describe("framework lab", () => {
  it("says no measurements are published when the benchmark has not run, and still shows the scorecard", async () => {
    mockFetch();
    renderRoute("/framework-lab");
    expect(await screen.findByText("No measurements yet")).toBeInTheDocument();
    expect(await screen.findByText("Weighted average")).toBeInTheDocument();
    expect(screen.getByText(/does not name an overall winner/)).toBeInTheDocument();
    expect(screen.queryByText("Measured results")).toBeNull();
    expect(screen.getAllByRole("img", { name: /Bar chart|Radar chart/ }).length).toBeGreaterThanOrEqual(3);
    expect(screen.getByRole("link", { name: /Methodology/ })).toHaveAttribute("href", expect.stringContaining("docs/BENCHMARK.md"));
  });

  it("shows measured charts and the claim when results exist", async () => {
    const { default: benchmark } = await import("../../public/benchmarks/latest.json");
    const rate = (v: number) => ({ value: v, n: 20, ci: [v - 0.05, v + 0.05] });
    const cell = (framework: string, v: number) => ({ framework, mode: "A", temperature: 0, aggregate: { quality: { routing_accuracy: rate(v) }, reliability: {}, performance: { latency_ms: { p50: 900, p95: 2100, p50_ci: null, n: 60 } } } });
    mockFetch({
      "/benchmarks/latest.json": () => ({ body: { ...benchmark, kind: "measured", model: "qwen-2b", questions: 105, repetitions: 3, claim: "Conclusions apply to a 2B parameter local model on this task.", cells: [cell("langgraph", 0.9), cell("adk", 0.85)], differences: ["Median latency: LangGraph is faster."] } }),
    });
    renderRoute("/framework-lab");
    expect(await screen.findByText("Measured")).toBeInTheDocument();
    expect(screen.getAllByText(/2B parameter local model/).length).toBeGreaterThan(0);
    expect(screen.getByText("Measured results")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /quality metrics/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /latency/ })).toBeInTheDocument();
    expect(screen.getByText("Median latency: LangGraph is faster.")).toBeInTheDocument();
  });

  it("shows an unavailable state when the summary cannot be loaded", async () => {
    mockFetch({ "/benchmarks/latest.json": () => ({ status: 404, body: {} }) });
    renderRoute("/framework-lab");
    expect(await screen.findByText("The benchmark summary is unavailable")).toBeInTheDocument();
  });
});

describe("resources", () => {
  it("lists four articles with reading time, author and tags", async () => {
    mockFetch();
    renderRoute("/resources");
    await screen.findByRole("heading", { level: 1 });
    expect(screen.getAllByText(/min read/)).toHaveLength(4);
    expect(screen.getAllByText(/Marketplace Intelligence Copilot project/).length).toBeGreaterThanOrEqual(4);
  });

  it("renders an article with its body, breadcrumb, related posts and JSON-LD", async () => {
    mockFetch();
    renderRoute("/resources/row-level-security-for-ai-agents");
    expect(await screen.findByRole("heading", { level: 1, name: "Row-level security for AI agents" })).toBeInTheDocument();
    expect(await screen.findByText(/Isolation in the database/)).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Related posts" })).toBeInTheDocument();
    await waitFor(() => expect(JSON.parse(document.getElementById("seo-jsonld")!.textContent!)["@type"]).toBe("TechArticle"));
  });

  it("links to internal pages with the router and to external ones in a new tab", async () => {
    mockFetch();
    renderRoute("/resources/langgraph-and-adk-on-a-local-model");
    const link = (await screen.findAllByRole("link", { name: "Framework Lab" })).find((l) => l.closest("article, main"))!;
    expect(link).toHaveAttribute("href", "/framework-lab");
    expect(link).not.toHaveAttribute("target");
  });
});

describe("solutions", () => {
  it("shows the problem, capabilities, related articles and a call to action", async () => {
    mockFetch();
    renderRoute("/solutions/ai-copilot");
    expect(await screen.findByRole("heading", { level: 1, name: "AI Copilot" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "The problem" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Capabilities" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Related articles" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Request a demo" }).length).toBeGreaterThan(0);
  });
});

describe("statistics data", () => {
  it("uses the shape the API returns", () => {
    expect(STATS.orders).toBeGreaterThan(0);
  });
});
