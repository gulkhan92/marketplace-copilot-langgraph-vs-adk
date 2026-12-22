import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { vi } from "vitest";
import { AuthProvider } from "@/lib/auth";
import { createTestRouter } from "@/router";
import benchmark from "../../public/benchmarks/latest.json";

export const STATS = {
  orders: 99441, customers: 96096, sellers: 3095, reviews: 99224, written_reviews: 40977,
  product_categories: 73, states: 27, period: { date_from: "2016-09-04", date_to: "2018-10-17" },
  source: "Olist Brazilian E-Commerce Public Dataset (CC BY-NC-SA 4.0)", note: "Illustrative scenario built on a public dataset.",
};

type Handler = (
  init: RequestInit | undefined,
  url: string,
) => {
  status?: number;
  body?: unknown;
  headers?: Record<string, string>;
  /** An event stream: each string is one chunk. `fail` ends the stream with a network error after the chunks. */
  chunks?: string[];
  fail?: boolean;
  /** Wait for the caller's abort signal after the chunks (a run that never finishes). */
  hang?: boolean;
};
export type Routes = Record<string, Handler>;

/** Replaces fetch. A route key ending in * matches every URL with that prefix. Unknown URLs answer 404, so a page cannot silently call an endpoint the test did not expect. */
export function mockFetch(routes: Routes = {}) {
  const defaults: Routes = {
    "/api/v1/public/stats": () => ({ body: STATS }),
    "/api/v1/auth/refresh": () => ({ status: 401, body: { title: "Unauthorized", detail: "no session" } }),
    "/benchmarks/latest.json": () => ({ body: benchmark }),
  };
  const all = { ...defaults, ...routes };
  const calls: { url: string; init?: RequestInit }[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    const handler = all[url] ?? Object.entries(all).find(([k]) => k.endsWith("*") && url.startsWith(k.slice(0, -1)))?.[1];
    const result = handler ? handler(init, url) : { status: 404, body: { title: "Not Found", detail: url } };
    const { status = 200, body = {}, headers = {} } = result;
    if (result.chunks) {
      const encoder = new TextEncoder();
      const chunks = result.chunks;
      const stream = new ReadableStream<Uint8Array>({
        async start(controller) {
          for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
          // An error discards chunks still in the queue, so let the reader take them first.
          await new Promise((resolve) => setTimeout(resolve, 15));
          if (result.fail) return controller.error(new TypeError("network error"));
          if (result.hang) {
            await new Promise<void>((resolve) => {
              if (init?.signal?.aborted) return resolve();
              init?.signal?.addEventListener("abort", () => resolve());
            });
            return controller.error(new DOMException("aborted", "AbortError"));
          }
          controller.close();
        },
      });
      return new Response(stream, { status, headers: { "Content-Type": "text/event-stream", ...headers } });
    }
    return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
  });
  vi.stubGlobal("fetch", fn);
  return { calls, fn };
}

export function renderRoute(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createTestRouter(path);
  const view = render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { ...view, router };
}
