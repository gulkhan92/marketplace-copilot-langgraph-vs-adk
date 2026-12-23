import { expect, test, type Page } from "@playwright/test";
import { CSP } from "../csp";
import { PUBLIC_PATHS } from "./fixtures";

/**
 * The production build under its Content Security Policy. A violation is reported by the browser
 * as an event and does not fail a page, so these tests collect the events and fail on any.
 */
async function watch(page: Page): Promise<string[]> {
  const found: string[] = [];
  await page.exposeFunction("__reportCsp", (text: string) => found.push(text));
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) => {
      void (window as unknown as { __reportCsp: (t: string) => void }).__reportCsp(`${e.violatedDirective} blocked ${e.blockedURI || "inline"} at ${location.pathname}`);
    });
  });
  return found;
}

test.beforeEach(async ({ page }) => {
  await page.route("**/api/v1/public/stats", (route) => route.fulfill({ json: { orders: 1, customers: 1, sellers: 1, reviews: 1, written_reviews: 1, product_categories: 1, states: 1, period: { date_from: "2016-09-04", date_to: "2018-10-17" }, source: "s", note: "n" } }));
  await page.route("**/api/v1/auth/refresh", (route) => route.fulfill({ status: 401, json: { title: "Unauthorized", detail: "no session" } }));
});

test("every page is served with the policy and the other security headers", async ({ request }) => {
  for (const path of ["/", "/platform", "/login", "/app", "/no-such-page"]) {
    const response = await request.get(path);
    expect(response.headers()["content-security-policy"], path).toBe(CSP);
    expect(response.headers()["x-content-type-options"]).toBe("nosniff");
    expect(response.headers()["x-frame-options"]).toBe("DENY");
  }
  // Scripts stay strict: no inline code, no eval, no wildcard anywhere.
  expect(CSP.split("; ").find((d) => d.startsWith("script-src"))).toBe("script-src 'self'");
  expect(CSP).not.toMatch(/unsafe-eval|\*/);
});

test("the public site runs without a single policy violation", async ({ page }) => {
  const violations = await watch(page);
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && /Content Security Policy/i.test(m.text()) && errors.push(m.text()));
  for (const path of PUBLIC_PATHS) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    // scroll so lazy sections and images load
    await page.evaluate(async () => {
      for (let y = 0; y < document.body.scrollHeight; y += 600) {
        window.scrollTo(0, y);
        await new Promise((r) => setTimeout(r, 30));
      }
    });
  }
  expect(violations).toEqual([]);
  expect(errors).toEqual([]);
});

test("charts and the contact form work under the policy", async ({ page }) => {
  const violations = await watch(page);
  await page.goto("/framework-lab");
  await page.waitForLoadState("networkidle");
  await expect(page.getByRole("img", { name: /Radar chart of the qualitative scorecard/ }).locator("svg").first()).toBeVisible();
  await page.goto("/contact");
  await page.getByLabel("Name").fill("Test person");
  await expect(page.getByRole("button", { name: /send/i })).toBeVisible();
  expect(violations).toEqual([]);
});

const PASSWORD = process.env.DEMO_ANALYST_PASSWORD;
const API = process.env.E2E_API ?? "http://localhost:8000";

test.describe("the signed-in application", () => {
  test.beforeAll(async ({ request }) => {
    const alive = await request.get(`${API}/api/v1/health/live`).then((r) => r.ok(), () => false);
    test.skip(!alive || !PASSWORD, `The API at ${API} is not running or the demo passwords are not set.`);
  });

  test("dashboards, dialogs, toasts and the copilot run without a policy violation", async ({ page }) => {
    // These tests use the real API, so the mocks of the other tests must not apply.
    await page.unroute("**/api/v1/auth/refresh");
    await page.unroute("**/api/v1/public/stats");
    const violations = await watch(page);
    await page.goto("/login");
    await page.getByLabel("Email").fill("analyst@example.com");
    await page.getByLabel("Password").fill(PASSWORD!);
    await page.getByRole("main").getByRole("button", { name: "Log in" }).click();
    await page.waitForURL(/\/app/);

    for (const path of ["/app", "/app/revenue", "/app/customers", "/app/delivery", "/app/sellers", "/app/reviews", "/app/lab", "/app/settings"]) {
      await page.goto(path);
      await page.waitForLoadState("networkidle");
      await page.evaluate(async () => {
        for (let y = 0; y < document.body.scrollHeight; y += 500) {
          window.scrollTo(0, y);
          await new Promise((r) => setTimeout(r, 40));
        }
      });
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    }
    // the chart image export draws the chart through an image element
    await page.goto("/app/revenue");
    await page.waitForLoadState("networkidle");
    await page.evaluate(async () => {
      for (let y = 0; y < document.body.scrollHeight; y += 500) {
        window.scrollTo(0, y);
        await new Promise((r) => setTimeout(r, 40));
      }
    });
    const png = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download Revenue over time as PNG" }).click();
    expect((await png).suggestedFilename()).toMatch(/\.png$/);
    await page.goto("/app/copilot");
    await page.getByRole("textbox", { name: "Your question" }).fill("How many orders were placed in August 2017?");
    await page.getByRole("button", { name: "Ask" }).click();
    await expect(page.getByTestId("turn").first()).toHaveAttribute("data-status", "done", { timeout: 30_000 });
    await page.getByRole("button", { name: "Copy" }).first().click();
    expect(violations).toEqual([]);
  });
});
