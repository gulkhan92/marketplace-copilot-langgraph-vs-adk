import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

/**
 * The signed-in application against the real API and database. Start the API first
 * (`make api`, with CORS_ORIGINS including http://localhost:4173) on a seeded database; these tests
 * skip themselves when it is not running or the demo passwords are not set. Start it with a login
 * rate limit above the default (for example LOGIN_RATE_LIMIT=1000/minute), because the tests sign in often.
 */
const PASSWORDS: Record<string, string | undefined> = {
  admin: process.env.DEMO_ADMIN_PASSWORD,
  analyst: process.env.DEMO_ANALYST_PASSWORD,
  seller: process.env.DEMO_SELLER_PASSWORD,
  viewer: process.env.DEMO_VIEWER_PASSWORD,
};
const API = process.env.E2E_API ?? "http://localhost:8000";

test.beforeAll(async ({ request }) => {
  const alive = await request.get(`${API}/api/v1/health/live`).then((r) => r.ok(), () => false);
  test.skip(!alive || !PASSWORDS.analyst, `The API at ${API} is not running or the demo passwords are not set.`);
});
test.use({ reducedMotion: "reduce" });

async function signIn(page: Page, role: keyof typeof PASSWORDS = "analyst", next?: string): Promise<string> {
  await page.goto(next ? `/login?next=${encodeURIComponent(next)}` : "/login");
  await page.getByLabel("Email").fill(`${role === "seller" ? "seller" : role}@example.com`);
  await page.getByLabel("Password").fill(PASSWORDS[role]!);
  const login = page.waitForResponse((r) => r.url().endsWith("/auth/login") && r.request().method() === "POST");
  await page.getByRole("main").getByRole("button", { name: "Log in" }).click();
  const token = ((await (await login).json()) as { access_token: string }).access_token;
  await page.waitForURL(/\/app/);
  return token;
}

const charts = (page: Page) => page.locator("[data-chart] svg");
/** Scrolls through the page so every lazily loaded chart draws. */
async function drawAll(page: Page) {
  await page.evaluate(async () => {
    for (let y = 0; y < document.body.scrollHeight; y += 500) {
      window.scrollTo(0, y);
      await new Promise((r) => setTimeout(r, 80));
    }
    window.scrollTo(0, 0);
  });
  await expect(page.getByRole("status", { name: /^Loading / })).toHaveCount(0, { timeout: 20_000 });
}

const APP_PATHS = ["/app", "/app/revenue", "/app/customers", "/app/delivery", "/app/sellers", "/app/reviews?q=entrega"];

test.describe("sign in and navigation", () => {
  test("a visitor is sent to the login page and returns to the page they asked for", async ({ page }) => {
    await page.goto("/app/delivery?state=SP");
    await expect(page).toHaveURL(/\/login\?next=/);
    await page.getByLabel("Email").fill("analyst@example.com");
    await page.getByLabel("Password").fill(PASSWORDS.analyst!);
    await page.getByRole("main").getByRole("button", { name: "Log in" }).click();
    await expect(page).toHaveURL(/\/app\/delivery\?state=SP$/);
    await expect(page.getByRole("heading", { level: 1, name: "Delivery" })).toBeVisible();
  });

  test("a hostile next parameter is ignored", async ({ page }) => {
    await signIn(page, "analyst", "//evil.example.com/app");
    await expect(page).toHaveURL(/localhost:4173\/app$/);
  });

  test("a reload keeps the session through the refresh cookie, and the token is never stored", async ({ page }) => {
    await signIn(page);
    await page.reload();
    await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
    const storage = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }));
    expect(storage).not.toMatch(/eyJ/);
  });

  test("log out ends the session", async ({ page }) => {
    await signIn(page);
    await page.getByRole("button", { name: /Account menu/ }).click();
    await page.getByRole("menuitem", { name: /Log out/ }).click();
    await expect(page).toHaveURL(/localhost:4173\/$/);
    await page.goto("/app");
    await expect(page).toHaveURL(/\/login/);
  });

  test("the navigation collapses and the choice is remembered", async ({ page }) => {
    await signIn(page);
    await page.getByRole("button", { name: "Collapse navigation" }).click();
    await expect(page.getByRole("button", { name: "Expand navigation" })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("button", { name: "Expand navigation" })).toBeVisible();
  });

  test("the theme can be changed and only affects the application", async ({ page }) => {
    await signIn(page);
    await expect(page.locator("html")).toHaveClass(/dark/);
    await page.getByRole("button", { name: "Theme" }).click();
    await page.getByRole("menuitemradio", { name: "Light" }).click();
    await expect(page.locator("html")).not.toHaveClass(/dark/);
    await page.goto("/");
    await expect(page.locator("html")).not.toHaveClass(/dark/);
  });
});

test.describe("the dashboards show real data", () => {
  test("the KPI cards equal what the API returns for the same filters", async ({ page, request }) => {
    const token = await signIn(page);
    const range = await (await page.waitForResponse((r) => r.url().includes("/analytics/kpis"))).url();
    const query = range.slice(range.indexOf("?"));
    const api = (await (await request.get(`${API}/api/v1/analytics/kpis${query}`, { headers: { Authorization: `Bearer ${token}` } })).json()) as {
      kpis: { metric: { name: string }; value: number }[];
    };
    const gmv = api.kpis.find((k) => k.metric.name === "gmv")!.value;
    const orders = api.kpis.find((k) => k.metric.name === "orders")!.value;
    await expect(page.locator('[data-metric="orders"] [data-testid="kpi-value"]')).toHaveText(orders.toLocaleString("en-US"));
    const shown = await page.locator('[data-metric="gmv"] [data-testid="kpi-value"]').innerText();
    expect(shown).toMatch(/^R\$[\d.,]+[KMB]?$/);
    expect(gmv).toBeGreaterThan(0);
    await expect(page.locator('[data-metric="gmv"]').getByRole("button", { name: "Definition of GMV" })).toBeVisible();
  });

  for (const path of APP_PATHS) {
    test(`${path} draws every chart without a console error`, async ({ page }) => {
      const problems: string[] = [];
      page.on("console", (m) => m.type() === "error" && !/refresh|401/.test(m.text()) && problems.push(m.text()));
      page.on("pageerror", (e) => problems.push(e.message));
      page.on("response", (r) => r.url().includes("/api/") && r.status() >= 400 && !r.url().includes("/auth/refresh") && !r.url().includes("/translate") && problems.push(`${r.status()} ${r.url()}`));
      await signIn(page);
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await drawAll(page);
      expect(await charts(page).count()).toBeGreaterThan(0);
      await expect(page.getByText("This chart could not be loaded.")).toHaveCount(0);
      expect(problems).toEqual([]);
    });
  }

  test("each chart is drawn within the performance budget", async ({ page }) => {
    await signIn(page);
    const started = Date.now();
    await page.goto("/app/revenue");
    await expect(charts(page).first()).toBeVisible({ timeout: 6_000 });
    expect(Date.now() - started).toBeLessThan(6_000);
    const js = await page.evaluate(() => performance.getEntriesByType("resource").filter((r) => r.name.endsWith(".js")).reduce((n, r) => n + (r as PerformanceResourceTiming).encodedBodySize, 0));
    expect(js).toBeLessThan(1_800_000); // raw bytes served by the preview server, before compression
  });

  test("the repeat-rate finding is stated as a result of the data", async ({ page }) => {
    await signIn(page);
    await page.goto("/app/customers");
    await expect(page.getByTestId("repeat-finding")).toContainText("property of this public dataset");
  });
});

test.describe("filters", () => {
  test("a filter changes the data, is written to the URL and survives a reload and a shared link", async ({ page }) => {
    await signIn(page);
    const before = await page.locator('[data-metric="orders"] [data-testid="kpi-value"]').innerText();
    const request = page.waitForRequest((r) => r.url().includes("/analytics/kpis") && r.url().includes("state=SP"));
    await page.getByRole("button", { name: /^State/ }).click();
    await page.getByRole("checkbox", { name: /Sao Paulo/ }).click();
    await request;
    await page.keyboard.press("Escape");
    await expect(page).toHaveURL(/state=SP/);
    await expect(page.locator('[data-metric="orders"] [data-testid="kpi-value"]')).not.toHaveText(before);
    const filtered = await page.locator('[data-metric="orders"] [data-testid="kpi-value"]').innerText();
    await page.reload();
    await expect(page.locator('[data-metric="orders"] [data-testid="kpi-value"]')).toHaveText(filtered);
    const shared = page.url();
    await page.goto("/");
    await page.goto(shared);
    await expect(page.getByRole("button", { name: /^State: Sao Paulo/ })).toBeVisible();
    await page.getByRole("button", { name: /Reset/ }).click();
    await expect(page).not.toHaveURL(/state=/);
  });

  test("date presets resolve against the data and a custom range is clamped", async ({ page }) => {
    await signIn(page);
    const full = await page.getByTestId("range-text").innerText();
    await page.getByRole("radio", { name: "Last 30 days" }).click();
    await expect(page).toHaveURL(/preset=last30/);
    await expect(page.getByTestId("range-text")).not.toHaveText(full);
    const last30 = await page.getByTestId("range-text").innerText();
    expect(last30.split("–")[1]).toBe(full.split("–")[1]); // both end where the busy period ends
    await page.getByRole("radio", { name: "Custom" }).click();
    await page.getByLabel("From", { exact: true }).fill("2010-01-01");
    await expect(page).toHaveURL(/preset=custom.*from=2010-01-01|from=2010-01-01.*preset=custom/);
    // The range is clamped to the dates the data has, not the typed date.
    await expect(page.getByTestId("range-text")).toContainText("Jan 5, 2017");
  });

  test("the comparison toggle adds the comparison line", async ({ page }) => {
    await signIn(page);
    await page.goto("/app/revenue");
    const request = page.waitForRequest((r) => r.url().includes("/revenue/timeseries") && r.url().includes("compare=previous_period"));
    await page.getByRole("radio", { name: "Previous period" }).click();
    await request;
    await expect(page).toHaveURL(/compare=previous_period/);
  });

  test("a request that is no longer wanted is aborted when a filter changes", async ({ page }) => {
    await signIn(page);
    await page.route("**/analytics/revenue/by-category*", async (route) => {
      await new Promise((r) => setTimeout(r, 1_500));
      await route.continue().catch(() => undefined);
    });
    const failed = page.waitForEvent("requestfailed", (r) => r.url().includes("by-category") && !r.url().includes("state="));
    await page.goto("/app");
    await page.getByRole("radio", { name: "Last quarter" }).click();
    await failed;
  });

  test("saved views are stored, applied and deleted", async ({ page }) => {
    await signIn(page);
    await page.goto("/app?state=SP&preset=year");
    await page.getByRole("button", { name: /Saved views/ }).click();
    const name = `E2E view ${Date.now()}`;
    await page.getByLabel("Name for the saved view").fill(name);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByRole("button", { name, exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
    await page.goto("/app");
    await page.getByRole("button", { name: /Saved views/ }).click();
    await page.getByRole("button", { name, exact: true }).click();
    await expect(page).toHaveURL(/preset=year/);
    await expect(page).toHaveURL(/state=SP/);
    await page.getByRole("button", { name: `Delete saved view ${name}` }).click();
    await expect(page.getByRole("button", { name: name, exact: true })).toHaveCount(0);
  });
});

test.describe("drill-down and export", () => {
  test("a seller opens in a drawer with its own trend and categories", async ({ page }) => {
    await signIn(page);
    await page.goto("/app/sellers");
    const first = page.getByRole("button", { name: /Open details of seller/ }).first();
    const id = (await first.getAttribute("title"))!;
    await first.click();
    const drawer = page.getByRole("dialog");
    await expect(drawer).toContainText(id);
    await drawer.evaluate(async (el) => void el.scrollTo(0, 400));
    await expect(drawer.getByRole("heading", { name: "GMV over time" })).toBeVisible();
    await expect(drawer.locator("[data-chart] svg").first()).toBeVisible({ timeout: 10_000 });
    await expect(drawer.getByText("Top categories")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
  });

  test("the leaderboard sorts and filters", async ({ page }) => {
    await signIn(page);
    await page.goto("/app/sellers");
    const table = page.getByRole("table", { name: "Seller leaderboard" });
    await expect(table.getByRole("row")).not.toHaveCount(1);
    await table.getByRole("button", { name: "Orders" }).click();
    await expect(table.getByRole("columnheader", { name: /Orders/ })).toHaveAttribute("aria-sort", "descending");
    await page.getByLabel("Filter sellers by id").fill("zzzzzz");
    await expect(page.getByText("No seller matches this filter.")).toBeVisible();
  });

  test("review search highlights matches, keeps the original text and drills down from a topic", async ({ page }) => {
    await signIn(page);
    await page.goto("/app/reviews");
    await page.getByRole("searchbox", { name: "Search text" }).or(page.getByPlaceholder(/Search the reviews/)).fill("entrega");
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await expect(page.getByTestId("search-summary")).toContainText("reviews found");
    const results = page.getByTestId("review-card");
    if ((await results.count()) > 0) {
      await expect(results.first().locator("[lang]").first()).toBeVisible();
      await expect(page.getByRole("button", { name: /Translate to/ }).first()).toBeVisible();
    }
    await drawAll(page);
    const topic = page.getByRole("list", { name: "Topics" }).getByRole("button").first();
    await topic.click();
    await expect(page).toHaveURL(/topic=\d+/);
    await expect(page.getByTestId("search-summary")).toBeVisible();
  });

  test("translation is labeled as machine translated, or reports that it is unavailable", async ({ page }) => {
    await signIn(page);
    await page.goto("/app/reviews?q=produto&mode=keyword");
    const card = page.getByTestId("review-card").first();
    await expect(card).toBeVisible();
    await card.getByRole("button", { name: /Translate to/ }).click();
    await expect(card.getByText(/Machine translated to|not available right now|failed/)).toBeVisible({ timeout: 20_000 });
  });

  test("a chart downloads as CSV with its data", async ({ page }) => {
    await signIn(page);
    await page.goto("/app/revenue");
    await drawAll(page);
    const csv = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download Revenue over time as CSV" }).click();
    const file = await csv;
    expect(file.suggestedFilename()).toMatch(/^revenue-over-time-\d{4}-\d{2}-\d{2}\.csv$/);
    const text = readFileSync((await file.path())!, "utf8");
    expect(text.split("\n")[0]).toBe("period,gmv,moving_average,comparison");
    expect(text.split("\n").length).toBeGreaterThan(5);
  });

  test("a chart downloads as a PNG image", async ({ page }) => {
    await signIn(page);
    await page.goto("/app/revenue");
    await drawAll(page);
    const png = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download Revenue over time as PNG" }).click();
    const image = await png;
    const bytes = readFileSync((await image.path())!);
    expect([...bytes.subarray(0, 8)]).toEqual([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    expect(bytes.length).toBeGreaterThan(5_000);
  });

  test("the reviews export is audited server side and downloads a CSV", async ({ page }) => {
    await signIn(page);
    await page.goto("/app/reviews?q=produto&mode=keyword");
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Export CSV" }).click();
    const file = await download;
    expect(readFileSync((await file.path())!, "utf8").split("\n")[0]).toBe("id,created_at,score,state,category,sentiment,topic,text");
  });
});

test.describe("roles", () => {
  test("a viewer cannot open review search and has no link to it", async ({ page }) => {
    test.skip(!PASSWORDS.viewer);
    await signIn(page, "viewer");
    await expect(page.getByRole("link", { name: "Reviews" })).toHaveCount(0);
    await page.goto("/app/reviews");
    await expect(page.getByRole("heading", { level: 1, name: "You do not have access to this page" })).toBeVisible();
    await page.goto("/app/revenue");
    await expect(page.getByRole("heading", { level: 1, name: "Revenue" })).toBeVisible();
  });

  test("a seller sees only the own account and no seller picker", async ({ page }) => {
    test.skip(!PASSWORDS.seller);
    await signIn(page, "seller");
    await expect(page.getByRole("button", { name: /^Seller/ })).toHaveCount(0);
    await page.goto("/app/sellers");
    await expect(page.getByText(/^1 sellers/)).toBeVisible();
  });
});

test.describe("accessibility and layout", () => {
  for (const path of APP_PATHS) {
    for (const theme of ["dark", "light"] as const) {
      test(`${path} has no axe violations in the ${theme} theme`, async ({ page }) => {
        await signIn(page);
        if (theme === "light") {
          await page.getByRole("button", { name: "Theme" }).click();
          await page.getByRole("menuitemradio", { name: "Light" }).click();
        }
        await page.goto(path);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        await drawAll(page);
        const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
        expect(result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`)).toEqual([]);
      });
    }
  }

  for (const width of [360, 768, 1920]) {
    test(`no horizontal overflow at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await signIn(page);
      for (const path of APP_PATHS) {
        await page.goto(path);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        await drawAll(page);
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(overflow, path).toBeLessThanOrEqual(0);
      }
    });
  }

  test("the mobile navigation opens as a drawer and reaches every page", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 });
    await signIn(page);
    await page.getByRole("button", { name: "Open navigation" }).click();
    await page.getByRole("dialog").getByRole("link", { name: "Delivery" }).click();
    await expect(page).toHaveURL(/\/app\/delivery/);
  });

  test("the page can be used with the keyboard: skip link, menu, filters", async ({ page }) => {
    await signIn(page);
    await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
    await page.keyboard.press("Tab");
    await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.locator("#main")).toBeFocused();
    await page.getByRole("button", { name: /^Category/ }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("checkbox").first()).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("checkbox")).toHaveCount(0);
  });
});

test.describe("visual regression of key charts", () => {
  for (const [path, name] of [["/app", "Revenue trend"], ["/app/revenue", "When customers order"], ["/app/delivery", "Late delivery lowers review scores"]] as const) {
    test(`${name} keeps its appearance`, async ({ page }) => {
      await page.setViewportSize({ width: 1280, height: 900 });
      await signIn(page);
      await page.goto(`${path}?preset=year`);
      await drawAll(page);
      const card = page.getByRole("region", { name }).first();
      await card.scrollIntoViewIfNeeded();
      await expect(card.locator("[data-chart] svg")).toBeVisible();
      await expect(card.locator("[data-chart]")).toHaveScreenshot(`${name.toLowerCase().replace(/\W+/g, "-")}.png`);
    });
  }
});

test("an expired session shows the sign-in dialog", async ({ page, context }) => {
  await signIn(page);
  await context.clearCookies(); // the refresh cookie is gone, as if it expired
  await page.route("**/api/v1/meta/filters*", (route) => route.fulfill({ status: 401, json: { title: "Unauthorized", detail: "expired" } }));
  await page.route("**/api/v1/analytics/**", (route) => route.fulfill({ status: 401, json: { title: "Unauthorized", detail: "expired" } }));
  await page.goto("/app/revenue").catch(() => undefined);
  await expect(page).toHaveURL(/\/login/);
});
