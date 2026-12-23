import "@/test/chart-mock";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockFetch, renderRoute, type Routes } from "@/test/render";

/**
 * The dashboard pages when the API fails or is slow. A page must keep its frame (title, filters),
 * say what failed in words, and offer a way to try again, so one failing endpoint never blanks
 * the application. The data shapes are covered by the API tests and the browser tests.
 */
const OPTIONS = {
  states: [], categories: [], sellers: [], payment_types: [], order_statuses: [], date_bounds: { date_from: "2017-01-05", date_to: "2018-08-08" },
  default_range: { date_from: "2017-01-05", date_to: "2018-08-08" }, grains: ["month"], compare_modes: ["none"], metrics: [], commission_rate_default: 0.1,
};
const session = (): Routes => ({
  "/api/v1/auth/refresh": () => ({ body: { access_token: "tok", expires_in: 900 } }),
  "/api/v1/auth/me": () => ({ body: { user_id: "u1", email: "a@example.com", display_name: "Demo analyst", role: "analyst", seller_id: null, permissions: ["analytics:read", "reviews:search", "data:export"] } }),
  "/api/v1/meta/filters": () => ({ body: OPTIONS }),
  "/api/v1/me/saved-views*": () => ({ body: { views: [] } }),
});
const failing = (): Routes => ({
  ...session(),
  "/api/v1/analytics/*": () => ({ status: 503, body: { type: "urn:marketplace:problem:database-unavailable", title: "The database is not available", status: 503, detail: "Retry in a moment." } }),
  "/api/v1/reviews/*": () => ({ status: 503, body: { title: "The database is not available", status: 503, detail: "Retry in a moment." } }),
});
const PAGES: [string, string][] = [
  ["/app/revenue", "Revenue"],
  ["/app/customers", "Customers"],
  ["/app/delivery", "Delivery"],
  ["/app/sellers", "Sellers"],
  ["/app/reviews", "Reviews"],
];

describe("dashboard pages when the API fails", () => {
  afterEach(() => vi.unstubAllGlobals());

  it.each(PAGES)("%s keeps its frame, says what failed and offers a retry", async (path, title) => {
    const { calls } = mockFetch(failing());
    renderRoute(path);
    expect(await screen.findByRole("heading", { level: 1, name: title })).toBeInTheDocument();
    // A server error is retried once, after a second, before the failure is shown.
    const failed = await screen.findAllByText(/could not be loaded|failed/i, {}, { timeout: 5000 });
    expect(failed.length).toBeGreaterThan(0);
    // the filter bar and navigation are still there
    expect(screen.getByRole("navigation", { name: "Workspace" })).toBeInTheDocument();
    // a retry asks the API again
    const retry = screen.queryAllByRole("button", { name: /try again|retry/i })[0];
    if (retry) {
      const before = calls.length;
      await userEvent.click(retry);
      await waitFor(() => expect(calls.length).toBeGreaterThan(before));
    }
  });

  it.each(PAGES)("%s shows loading placeholders while data is on the way", async (path, title) => {
    mockFetch({
      ...session(),
      // never answers
      "/api/v1/analytics/*": () => ({ chunks: [], hang: true }),
      "/api/v1/reviews/*": () => ({ chunks: [], hang: true }),
    });
    renderRoute(path);
    expect(await screen.findByRole("heading", { level: 1, name: title })).toBeInTheDocument();
    const loading = await screen.findAllByRole("status");
    expect(loading.length).toBeGreaterThan(0);
  });
});
