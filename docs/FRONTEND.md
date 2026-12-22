# Frontend (apps/web)

React 19, TypeScript, Vite, React Router, TanStack Query, Tailwind CSS v4, Radix UI primitives
(shadcn/ui pattern), lucide-react, Apache ECharts (lazy, SVG renderer), `@fontsource-variable/inter`
(self-hosted). Phase 9 delivers the design system and the public website. The authenticated
dashboards and the copilot interface follow in Phases 10 and 11; `/app` is only a signed-in landing
page for now.

## Commands

| Command | Purpose |
|---|---|
| `make web-install` | `npm ci` and the Playwright browser |
| `make web-dev` | Dev server on 5173, `/api` proxied to `VITE_API_PROXY` (default `http://localhost:8000`) |
| `make web-build` | Syncs the benchmark summary, writes the sitemap, type checks and builds |
| `make web-test` | 133 Vitest tests (components, pages, forms, tokens, axe) |
| `make web-e2e` | 91 Playwright tests against the production build (responsive, axe with contrast, keyboard, performance hygiene) |
| `make web-lighthouse` | Lighthouse on the build with a mock API; fails below 90 in any category |

## Design system

Tokens live in `src/styles/index.css` as CSS variables mapped into Tailwind with `@theme inline`:
a deep navy primary (`#0B1F3A`), one teal accent, a gray scale, semantic success, warning and danger
colors, radius, three elevations and motion tokens. The grid is an 8 px rhythm, a 12 column layout
and a 1280 px content width (`container-page`). Inter Variable with a type scale (`text-display`,
`text-h1` to `text-h4`, `text-body-lg`, `text-caption`) and tabular numerals (`num`). The light theme
serves the public site, and a `.dark` theme is defined for the application. Animations stop under
`prefers-reduced-motion`.

`src/lib/contrast.test.ts` reads the CSS and checks every text and background pair of both themes
for 4.5:1 and the focus ring for 3:1, so a token change cannot silently break contrast.

Components (`src/components/ui`): button, badge, card, form controls with validation wiring
(`Field` connects label, hint and error through `aria-describedby`), accordion, tabs, dialog, sheet
(the mobile drawer), tooltip, table, toast (sonner, loaded after first paint), skeleton, empty
state, breadcrumb and the navigation menu behind the mega-menu.

## Pages

Home, solutions (index and six details), platform, Framework Lab, security, resources (index and four
MDX articles), about, contact, privacy, terms, cookies, login, a workspace landing page, 404 and an
error page. Every page is its own chunk; the home page is in the entry chunk because a lazy route
would delay the first paint. Every page has one `h1`, the landmarks, a skip link, a canonical URL and
Open Graph tags (`src/lib/seo.tsx`). The home page adds Organization JSON-LD and articles add
TechArticle JSON-LD. `public/sitemap.xml` and `robots.txt` are generated from the routes.

### Data on the pages

* The statistics band reads `GET /api/v1/public/stats`. It shows skeletons of fixed size while
  loading and a plain "unavailable" message on failure. No figure is hardcoded.
* The Framework Lab and the home page teaser read `/benchmarks/latest.json`, a copy of
  `docs/benchmarks/latest.json` made by `npm run sync:benchmark`. With `kind: "none"` the page says
  that no measurements are published and shows only the scorecard and the footprint; with `stub` it
  says the figures are not a measurement; quality and latency charts appear only for `measured`.
* The contact form posts to `POST /api/v1/public/contact`.

### Content rules

The brand name is in `src/content/site.ts` and is fictional, which the footer and the FAQ say. There
are no people, testimonials or invented customers: the three scenarios are labelled "Illustrative
scenario". The security section lists only controls that exist in the code, and claims no
certification. The four articles are written from the project's documents and state what was not
measured.

## Quality gates

| Gate | Result when this phase was built |
|---|---|
| Type check (`tsc --noEmit`) | clean |
| Vitest | 133 passed |
| Playwright (Chromium) | 91 passed: Log in reachable from all 23 routes, no horizontal overflow at 360, 768, 1280 and 1920 px, axe (WCAG 2.0 to 2.2 A and AA plus best practices) with zero violations on desktop and phone for every route, keyboard checks, layout shift below 0.1, no request to another origin |
| Lighthouse (mobile, simulated throttling, production build) | home 100 / 100 / 100 / 100 (performance, accessibility, best practices, SEO); framework lab, an article and contact 95 to 96 performance, 100 for the rest |

Browser tests mock the API. The API's own tests cover the contact endpoint.

## The application (Phase 10)

The signed-in application lives in `src/app` and is a separate lazy chunk behind `/app`, outside the
public page shell. It uses the dark theme by default (light and system are available; the class is set
only while the application is mounted, so the public site stays light).

| Part | Where |
|---|---|
| Shell: collapsible navigation, top bar (global review search, theme, account menu), breadcrumbs, skip link, mobile drawer | `AppShell.tsx`, `nav.ts` |
| Filters: date presets, custom range, state, category, seller, comparison. Synced to the URL; saved views in `app.saved_views` | `filters.ts`, `dashboard.tsx`, `components/FilterBar.tsx`, `SavedViews.tsx` |
| Data fetching: TanStack Query, key per account and URL, abort on filter change through the request signal, no retry on 4xx | `dashboard.tsx` |
| Auth: silent renewal, one retry after a 401, session ended and idle dialogs, role guards | `lib/auth.tsx`, `components/SessionGuard.tsx`, `components/Forbidden.tsx` |
| Charts: one theme file, option builders as pure functions, a card with skeleton, error, empty state, PNG and CSV download | `charts/theme.ts`, `charts/options.ts`, `components/ChartCard.tsx`, `export.ts` |
| Pages: Overview, Revenue, Customers, Delivery, Sellers (virtualized leaderboard, drawer), Reviews | `pages/` |

Choices worth knowing:

* **Presets are relative to the data.** "Last 30 days", "Last quarter" and "Last 12 months" end where the
  busy period of the dataset ends (the default range of `/meta/filters`). The first and last weeks of
  the public dataset hold a handful of orders, so a window ending there would be empty.
* **The Brazil map is a tile cartogram**, one tile per state in its approximate place, colored by value.
  It needs no geometry file, keeps small states readable and works with the same accessibility cues as
  the other charts.
* **Peak annotations come from the data.** The highest point of a revenue series is marked, and it is
  named "Black Friday 2017" only when the peak really falls in the week or month of 24 November 2017.
* **Color is never the only cue.** Arrows and signs on changes, dashed and dotted lines, and pattern
  fills where several categories share a chart. Categorical colors keep 3:1 against the card in both
  themes; `contrast.test.ts` also checks the semantic fills of the dark theme.
* **Units** are in axis titles, money uses `Intl.NumberFormat` (BRL), times use America/Sao_Paulo.
* **Sparklines** are inline SVG, so the overview's eight trends cost no chart library; the library
  loads when the first chart nears the viewport.
* **Copilot, Framework Lab and Admin** navigation entries are not present: those pages are Phase 11
  and a link must not lead to placeholder content.

### Testing the application

* `npm test`: formatting, filter and URL logic, presets, chart option builders, exports, KPI and delta
  logic, the seller table, auth renewal and the idle dialog, route guards (169 tests with the public site).
* `npm run e2e` runs `e2e/app.spec.ts` against the real API and a seeded database (it skips itself when
  the API is not running). Start the API with `CORS_ORIGINS=http://localhost:5173,http://localhost:4173`
  and `LOGIN_RATE_LIMIT=1000/minute`. It covers login and redirects, KPIs equal to the API response,
  filters in the URL, saved views, drill-down from a seller and a topic, CSV and PNG downloads, roles,
  axe in both themes on every page, no overflow at 360, 768 and 1920 px, keyboard use, a performance
  budget, and visual regression of three charts (`e2e/__screenshots__`, taken on macOS; regenerate with
  `--update-snapshots` on another platform).
* The data in the repository's database is the **synthetic** warehouse of `make perf-seed` (99,000
  orders, 3,000 sellers). It exercises every chart at realistic volume, but its patterns (a flat
  on-time rate, uniform categories) are not those of the real dataset.

## Deviations from the plan

* **Photographs.** None were downloaded. The pages use illustrations authored in the repository
  (`scripts/build-illustrations.mjs`) and `public/images/ATTRIBUTION.md` says so. `npm run images`
  converts photographs to responsive WebP when they are listed in `scripts/images.json`.
* **Framer Motion** is not used: the site has no animation that needs it, and it would add weight.
* **shadcn/ui** is used as a pattern (Radix primitives, class-variance-authority, tailwind-merge)
  with components written in the repository, not generated by the CLI.
* **Phase 10.** The shell has no separate date control in the top bar: the date range sits in the
  filter bar directly below it. Review translation uses the local model and reports when it is not
  running. The leaderboard loads the top 100 sellers and sorts, filters and pages them in the browser.
  Real photographs and a Brazil geometry file were not added (see the tile map above).
* **Lint.** There is no ESLint configuration yet; the type check and the tests run. CI and lint
  belong to Phase 12.
* **Server rendering.** The site is a single page application. Crawlers that run JavaScript see the
  per-page titles and metadata; there is no prerendering.

## Known limits

* The access token is in memory, so a reload restores the session from the refresh cookie on the
  login and workspace pages only.
* Chart rendering is not covered by jsdom tests (they stub the chart); the Playwright tests check
  that the chart's SVG is drawn.
