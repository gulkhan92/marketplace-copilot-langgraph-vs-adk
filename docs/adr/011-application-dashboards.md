# ADR 011: Application shell and dashboards

Status: accepted (Phase 10)

## Context

The signed-in application must show real analytics from the API, keep filters shareable, stay fast, and
remain accessible in a dark and a light theme, without adding weight to the public site.

## Decisions

1. **Own route tree, own chunk.** `/app` sits outside the public page shell and is lazy. The theme class
   is applied only while it is mounted.
2. **Filters in the URL.** One validated parse and serialize function (`filters.ts`) is the single source of
   truth; saved views go through the same function, so a stale or edited value cannot break a page.
3. **Server-side metrics only.** Pages never compute a metric. Every number comes from an endpoint backed by
   the semantic layer, and tests compare the screen with the API.
4. **Pure option builders.** Chart options are plain functions of data and theme tokens, tested without a DOM.
5. **A tile cartogram instead of a choropleth.** It avoids shipping geometry and keeps small states readable.
6. **Small backend additions** where the plan's charts had no data: delivery insights, customers by state and
   orders per customer, review score distribution, seller trends, saved views and review translation. Each
   has tests against an independent calculation.
7. **Sellers are paged client side** from the top 100, virtualized so only visible rows are in the document.

## Consequences

* The application chunk is loaded only after sign-in; the chart library loads when a chart nears the viewport.
* The synthetic warehouse is used for browser tests; results on the real dataset will differ in shape, not
  in logic.
