import { test as base, expect, type Page } from "@playwright/test";

export const STATS = {
  orders: 99441,
  customers: 96096,
  sellers: 3095,
  reviews: 99224,
  written_reviews: 40977,
  product_categories: 73,
  states: 27,
  period: { date_from: "2016-09-04", date_to: "2018-10-17" },
  source: "Olist Brazilian E-Commerce Public Dataset (CC BY-NC-SA 4.0)",
  note: "Illustrative scenario built on a public dataset.",
};

/** The API is mocked in browser tests: the pages are tested here, the API has its own tests. */
export async function mockApi(page: Page, stats: object | null = STATS) {
  await page.route("**/api/v1/public/stats", (route) =>
    stats ? route.fulfill({ json: stats }) : route.fulfill({ status: 503, json: { title: "Unavailable", detail: "down" } }),
  );
  await page.route("**/api/v1/auth/refresh", (route) => route.fulfill({ status: 401, json: { title: "Unauthorized", detail: "no session" } }));
}

export const test = base.extend<{ api: void }>({
  api: [async ({ page }, use) => {
    await mockApi(page);
    await use();
  }, { auto: true }],
});
export { expect };

export const PUBLIC_PATHS = [
  "/", "/solutions", "/solutions/revenue-growth-analytics", "/solutions/logistics-delivery-performance",
  "/solutions/customer-voice-intelligence", "/solutions/seller-performance", "/solutions/ai-copilot", "/solutions/forecasting",
  "/platform", "/framework-lab", "/security", "/resources", "/resources/langgraph-and-adk-on-a-local-model",
  "/resources/compiling-metric-queries", "/resources/row-level-security-for-ai-agents", "/resources/hybrid-retrieval-portuguese-reviews",
  "/about", "/contact", "/legal/privacy", "/legal/terms", "/legal/cookies", "/login", "/no-such-page",
];
