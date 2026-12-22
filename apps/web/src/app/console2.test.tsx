import "@/test/chart-mock";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { mockFetch, renderRoute, type Routes } from "@/test/render";

const ANALYST = ["analytics:read", "reviews:search", "data:export", "copilot:use", "lab:use"];
const ADMIN = [...ANALYST, "users:manage", "audit:read"];
const OPTIONS = { states: [], categories: [], sellers: [], payment_types: [], order_statuses: [], date_bounds: { date_from: "2017-01-05", date_to: "2018-08-08" }, default_range: { date_from: "2017-01-05", date_to: "2018-08-08" }, grains: [], compare_modes: [], metrics: [], commission_rate_default: 0.1 };
const me = (role: string, permissions: string[]) => ({ user_id: "u-me", email: `${role}@example.com`, display_name: `Demo ${role}`, role, seller_id: null, permissions });
const session = (role: string, permissions: string[]): Routes => ({
  "/api/v1/auth/refresh": () => ({ body: { access_token: "tok", expires_in: 900 } }),
  "/api/v1/auth/me": () => ({ body: me(role, permissions) }),
  "/api/v1/meta/filters": () => ({ body: OPTIONS }),
  "/api/v1/me/saved-views*": () => ({ body: { views: [] } }),
});

const RUN_ID = "11111111-1111-4111-8111-111111111111";
const run = { benchmark_run_id: RUN_ID, framework: "adk", mode: "A", model: "m", split: "dev", temperature: 0, started_at: "2026-12-14T10:00:00", finished_at: null, results: 8, failed: 1, route_accuracy: 0.75, p50_ms: 1200 };
const labRoutes = (golden = true, llm = true): Routes => ({
  "/api/v1/lab/status": () => ({ body: { golden_available: golden, golden_path: "data/eval/golden_questions.jsonl", llm_reachable: llm, running_job: null, docs: "docs/COMPARISON.md" } }),
  "/api/v1/lab/runs?*": () => ({ body: { runs: [run] } }),
  [`/api/v1/lab/runs/${RUN_ID}`]: () => ({ body: { run, categories: [{ category: "simple_metric", n: 4, route_ok: 0.5, answer_fact_ok: 1, probe_ok: null, failed: 0 }], latency_ms: [800, 1200, 2000], p50_ms: 1200, p95_ms: 2000, tokens: { in: 500, out: 80 } } }),
  [`/api/v1/lab/runs/${RUN_ID}/failures*`]: () => ({ body: { total: 1, golden_available: golden, failures: [{ result_id: 1, question_id: "q-17", category: "simple_metric", language: "en", repetition: 1, failed_checks: ["route_ok"], error: null, scores: { route_ok: false }, metrics: { latency_ms: 900 }, question: golden ? "How many orders in 2017?" : null, expected: golden ? { expected_route: ["analytics"] } : null, trace: [{ seq: 1, type: "guard", name: "input_guard" }] }] } }),
});

describe("framework lab", () => {
  it("recomputes the weighted totals from the weights and resets them", async () => {
    mockFetch({ ...session("analyst", ANALYST), ...labRoutes() });
    renderRoute("/app/lab");
    const langgraph = await screen.findByTestId("total-langgraph");
    const adk = screen.getByTestId("total-adk");
    const before = [langgraph.textContent, adk.textContent];
    const sliders = screen.getAllByRole("slider");
    expect(sliders.length).toBeGreaterThanOrEqual(16);
    for (const s of sliders) expect(s).toHaveValue("1");
    sliders.forEach((s, i) => fireEvent.change(s, { target: { value: i === 0 ? "5" : "0" } }));
    await waitFor(() => expect([langgraph.textContent, adk.textContent]).not.toEqual(before));
    expect(screen.getByTestId("gaps")).toBeInTheDocument();
    for (const s of screen.getAllByRole("slider")) fireEvent.change(s, { target: { value: "0" } });
    await waitFor(() => expect(langgraph).toHaveTextContent("n/a"));
    await userEvent.click(screen.getByRole("button", { name: "Reset to equal" }));
    await waitFor(() => expect(langgraph.textContent).toBe(before[0]));
  });

  it("lists stored runs, shows accuracy and latency, and opens a failure with its trace", async () => {
    mockFetch({ ...session("analyst", ANALYST), ...labRoutes() });
    renderRoute("/app/lab");
    expect(await screen.findByRole("table", { name: "Benchmark runs" })).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: /Grouped bar chart of accuracy for 1 question categories/ })).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: /Histogram of the latency of 3 runs/ })).toBeInTheDocument();
    expect(screen.getByText(/Median 1.20 s/)).toBeInTheDocument();
    const failure = await screen.findByTestId("failure");
    expect(within(failure).getByText("Wrong route")).toBeInTheDocument();
    await userEvent.click(within(failure).getByRole("button", { name: /q-17/ }));
    expect(within(failure).getByText("How many orders in 2017?")).toBeInTheDocument();
    expect(within(failure).getByTestId("failure-trace")).toHaveTextContent("input_guard");
    expect(screen.queryByRole("button", { name: /Start run/ })).toBeNull(); // analysts cannot start runs
    expect(screen.getByRole("link", { name: /Full comparison report/ })).toHaveAttribute("href", expect.stringContaining("docs/COMPARISON.md"));
  });

  it("explains missing question text, an empty run list and a blocked start for an admin", async () => {
    const { calls } = mockFetch({ ...session("admin", ADMIN), ...labRoutes(false, false) });
    renderRoute("/app/lab");
    expect(await screen.findByText(/golden question set .* is not in this checkout/)).toBeInTheDocument();
    expect(await screen.findByTestId("run-blocked")).toHaveTextContent("golden question set is not in this checkout");
    expect(screen.getByRole("button", { name: /Start run/ })).toBeDisabled();
    expect(calls.some((c) => c.url.endsWith("/lab/runs") && c.init?.method === "POST")).toBe(false);
  });

  it("starts a run as an admin and follows the job", async () => {
    let polls = 0;
    const { calls } = mockFetch({
      ...session("admin", ADMIN),
      ...labRoutes(),
      "/api/v1/lab/runs": (init) => ({ status: 202, body: { job_id: "j1", status: "running", split: "dev", limit: 5, frameworks: ["langgraph", "adk"], repetitions: 1, started_at: "x", finished_at: null, exit_code: null, output: [] }, headers: { "X-Method": String(init?.method) } }),
      "/api/v1/lab/jobs/j1": () => ({ body: { job_id: "j1", status: ++polls < 2 ? "running" : "finished", split: "dev", limit: 5, frameworks: ["langgraph", "adk"], repetitions: 1, started_at: "x", finished_at: null, exit_code: 0, output: ["measured 5 questions"] } }),
    });
    renderRoute("/app/lab");
    const button = await screen.findByRole("button", { name: /Start run/ });
    await waitFor(() => expect(button).toBeEnabled());
    const limit = screen.getByLabelText("Questions");
    fireEvent.change(limit, { target: { value: "5" } });
    await userEvent.click(button);
    expect(await screen.findByTestId("job")).toHaveTextContent("running");
    expect(JSON.parse(String(calls.find((c) => c.url.endsWith("/lab/runs") && c.init?.method === "POST")!.init!.body))).toEqual({ split: "dev", limit: 5, frameworks: ["langgraph", "adk"], repetitions: 1 });
    await waitFor(() => expect(screen.getByTestId("job")).toHaveTextContent("finished"), { timeout: 5000 });
    expect(screen.getByTestId("job")).toHaveTextContent("measured 5 questions");
  });

  it("is forbidden for a seller", async () => {
    mockFetch(session("seller", ["analytics:read", "reviews:search", "copilot:use"]));
    renderRoute("/app/lab");
    expect(await screen.findByRole("heading", { level: 1, name: "You do not have access to this page" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Framework Lab" })).toBeNull();
  });

  it("shows an empty state when no run is stored", async () => {
    mockFetch({ ...session("analyst", ANALYST), ...labRoutes(), "/api/v1/lab/runs?*": () => ({ body: { runs: [] } }) });
    renderRoute("/app/lab");
    expect(await screen.findByRole("heading", { name: "No benchmark runs are stored yet" })).toBeInTheDocument();
    expect(screen.getByTestId("bench-banner")).toHaveTextContent(/No published measurement/);
  });
});

const USERS = [
  { user_id: "u-me", email: "admin@example.com", display_name: "Demo admin", role: "admin", seller_id: null, is_active: true, created_at: "2026-12-01T10:00:00Z" },
  { user_id: "u-2", email: "analyst@example.com", display_name: "Ana Lyst", role: "analyst", seller_id: null, is_active: true, created_at: "2026-12-02T10:00:00Z" },
  { user_id: "u-3", email: "old@example.com", display_name: "Old Account", role: "viewer", seller_id: null, is_active: false, created_at: "2026-12-03T10:00:00Z" },
];
const adminRoutes = (extra: Routes = {}): Routes => ({
  ...session("admin", ADMIN),
  "/api/v1/admin/users": (init) => (init?.method === "POST" ? { status: 201, body: { ...USERS[1], user_id: "u-new" } } : { body: USERS }),
  "/api/v1/admin/audit-log*": () => ({ body: [{ audit_id: 9, ts: "2026-12-14T10:00:00", actor_id: "u-2", actor_email: "analyst@example.com", action: "login_failed", resource: null, detail: { reason: "bad password" } }] }),
  "/api/v1/admin/system": () => ({ body: { version: "0.3.0", environment: "development", checked_at: "2026-12-14T10:00:00+00:00", components: [{ name: "Database", status: "ok", detail: "Reachable and migrated.", latency_ms: 2.5 }, { name: "Language model server", status: "down", detail: "Not reachable. Dashboards work; the copilot is unavailable.", latency_ms: null }, { name: "Embedding model", status: "degraded", detail: "Semantic search is off.", latency_ms: null }], model_settings: { model: "m", thinking: false, retrieval: { rrf_k: 60 }, editable: false } } }),
  ...extra,
});

describe("administration", () => {
  it("lists users, blocks changes to oneself, changes a role and disables a user", async () => {
    const { calls } = mockFetch(adminRoutes({ "/api/v1/admin/users/u-2": () => ({ body: { ...USERS[1], role: "viewer" } }) }));
    renderRoute("/app/admin");
    const rows = await screen.findAllByTestId("user-row");
    expect(rows).toHaveLength(3);
    expect(within(rows[0]!).getByText("This is you")).toBeInTheDocument();
    expect(within(rows[0]!).getByLabelText("Role of admin@example.com")).toBeDisabled();
    await userEvent.selectOptions(within(rows[1]!).getByLabelText("Role of analyst@example.com"), "viewer");
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/users/u-2") && JSON.parse(String(c.init!.body)).role === "viewer")).toBe(true));
    await userEvent.click(within(rows[1]!).getByRole("button", { name: "Disable" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/users/u-2") && JSON.parse(String(c.init!.body)).is_active === false)).toBe(true));
    expect(within(rows[2]!).getByRole("button", { name: "Enable" })).toBeInTheDocument();
  });

  it("validates a new user and creates it", async () => {
    const { calls } = mockFetch(adminRoutes());
    renderRoute("/app/admin");
    await userEvent.click(await screen.findByRole("button", { name: /New user/ }));
    const dialog = await screen.findByRole("dialog", { name: "New user" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Create user" }));
    expect(await within(dialog).findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(within(dialog).getByText("Use at least 12 characters.")).toBeInTheDocument();
    await userEvent.selectOptions(within(dialog).getByLabelText("Role"), "seller");
    await userEvent.type(within(dialog).getByLabelText("Email"), "new@example.com");
    await userEvent.type(within(dialog).getByLabelText("Name"), "New Seller");
    await userEvent.type(within(dialog).getByLabelText("Initial password"), "a-long-password-1");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create user" }));
    expect(await within(dialog).findByText(/seller id is required/)).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText("Seller id"), "s-100");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create user" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "New user" })).toBeNull());
    const post = calls.find((c) => c.url.endsWith("/admin/users") && c.init?.method === "POST")!;
    expect(JSON.parse(String(post.init!.body))).toMatchObject({ email: "new@example.com", role: "seller", seller_id: "s-100", password: "a-long-password-1" });
  });

  it("shows the server's reason when a user cannot be created", async () => {
    mockFetch(adminRoutes({ "/api/v1/admin/users": (init) => (init?.method === "POST" ? { status: 409, body: { detail: "The email is already registered or the seller does not exist." } } : { body: USERS }) }));
    renderRoute("/app/admin");
    await userEvent.click(await screen.findByRole("button", { name: /New user/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Email"), "dup@example.com");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Dup");
    await userEvent.type(within(dialog).getByLabelText("Initial password"), "a-long-password-1");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create user" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("already registered");
  });

  it("filters and exports the audit log", async () => {
    const { calls } = mockFetch(adminRoutes({ "/api/v1/admin/audit-log.csv*": () => ({ headers: { "Content-Type": "text/csv" }, body: "x" }) }));
    renderRoute("/app/admin");
    await userEvent.click(await screen.findByRole("tab", { name: "Audit log" }));
    const rows = await screen.findAllByTestId("audit-row");
    expect(rows[0]).toHaveTextContent("login_failed");
    expect(rows[0]).toHaveTextContent("analyst@example.com");
    await userEvent.click(screen.getByRole("button", { name: /^Action/ }));
    await userEvent.click(await screen.findByRole("checkbox", { name: "login_failed" }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("/audit-log?") && c.url.includes("action=login_failed"))).toBe(true));
    await userEvent.keyboard("{Escape}");
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-12-01" } });
    await waitFor(() => expect(calls.some((c) => c.url.includes("date_from=2026-12-01"))).toBe(true));
    await userEvent.selectOptions(screen.getByLabelText("User"), "u-2");
    await waitFor(() => expect(calls.some((c) => c.url.includes("actor_id=u-2"))).toBe(true));
  });

  it("shows component health with status words, not only color, and read-only settings", async () => {
    mockFetch(adminRoutes());
    renderRoute("/app/admin");
    await userEvent.click(await screen.findByRole("tab", { name: "System" }));
    const components = await screen.findAllByTestId("component");
    expect(components.map((c) => c.textContent)).toEqual([expect.stringContaining("Healthy"), expect.stringContaining("Down"), expect.stringContaining("Degraded")]);
    expect(screen.getByText(/Read-only/)).toBeInTheDocument();
    expect(screen.getByTestId("model-settings")).toHaveTextContent("rrf_k");
    expect(screen.queryByRole("textbox", { name: /model/i })).toBeNull();
  });

  it("is forbidden for an analyst", async () => {
    mockFetch(session("analyst", ANALYST));
    renderRoute("/app/admin");
    expect(await screen.findByRole("heading", { level: 1, name: "You do not have access to this page" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Admin" })).toBeNull();
  });
});

describe("settings", () => {
  const settingsRoutes = (extra: Routes = {}): Routes => ({ ...session("analyst", ANALYST), ...extra });

  it("saves the display name and shows it in the account menu", async () => {
    const { calls } = mockFetch(settingsRoutes({ "/api/v1/me/profile": () => ({ body: { display_name: "Ada Example" } }) }));
    renderRoute("/app/settings");
    const field = await screen.findByLabelText("Display name");
    expect(screen.getByRole("button", { name: "Save profile" })).toBeDisabled();
    await userEvent.clear(field);
    await userEvent.type(field, "Ada Example");
    await userEvent.click(screen.getByRole("button", { name: "Save profile" }));
    expect(await screen.findByRole("button", { name: /Account menu for Ada Example/ })).toBeInTheDocument();
    expect(JSON.parse(String(calls.find((c) => c.url.endsWith("/me/profile"))!.init!.body))).toEqual({ display_name: "Ada Example" });
  });

  it("validates a password change and reports the server's answer", async () => {
    let wrong = true;
    mockFetch(settingsRoutes({ "/api/v1/auth/password": () => (wrong ? { status: 403, body: { detail: "The current password is not correct." } } : { body: { status: "changed", other_sessions_closed: 2 } }) }));
    renderRoute("/app/settings");
    await userEvent.click(await screen.findByRole("tab", { name: "Password" }));
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("Enter your current password.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Current password"), "old-password-1");
    await userEvent.type(screen.getByLabelText("New password"), "short");
    await userEvent.type(screen.getByLabelText("Repeat the new password"), "different");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("Use at least 12 characters.")).toBeInTheDocument();
    expect(screen.getByText("The two passwords do not match.")).toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("New password"));
    await userEvent.type(screen.getByLabelText("New password"), "a-new-long-password");
    await userEvent.clear(screen.getByLabelText("Repeat the new password"));
    await userEvent.type(screen.getByLabelText("Repeat the new password"), "a-new-long-password");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The current password is not correct.");
    wrong = false;
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByRole("status")).toHaveTextContent("2 other sessions were signed out");
    expect(screen.getByLabelText("Current password")).toHaveValue("");
  });

  it("lists saved views with a link to each page and deletes one", async () => {
    const view = { view_id: "v1", name: "SP year", page: "revenue", filters: { preset: "year", state: ["SP"] }, created_at: "2026-12-10T10:00:00Z" };
    let views = [view];
    const { calls } = mockFetch(settingsRoutes({ "/api/v1/me/saved-views": () => ({ body: { views } }), "/api/v1/me/saved-views/v1": () => { views = []; return { status: 204 }; } }));
    renderRoute("/app/settings");
    await userEvent.click(await screen.findByRole("tab", { name: "Saved views" }));
    const link = await screen.findByRole("link", { name: "SP year" });
    expect(link).toHaveAttribute("href", "/app/revenue?preset=year&state=SP");
    await userEvent.click(screen.getByRole("button", { name: "Delete saved view SP year" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/saved-views/v1") && c.init?.method === "DELETE")).toBe(true));
    expect(await screen.findByText(/You have no saved views/)).toBeInTheDocument();
  });

  it("changes the theme", async () => {
    mockFetch(settingsRoutes());
    renderRoute("/app/settings");
    await userEvent.click(await screen.findByRole("tab", { name: "Theme" }));
    await userEvent.click(screen.getByRole("radio", { name: "Light" }));
    expect(document.documentElement).not.toHaveClass("dark");
    expect(window.localStorage.getItem("app-theme")).toBe("light");
    await userEvent.click(screen.getByRole("radio", { name: "Dark" }));
    expect(document.documentElement).toHaveClass("dark");
  });
});
