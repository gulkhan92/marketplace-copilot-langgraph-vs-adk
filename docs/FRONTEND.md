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

## Deviations from the plan

* **Photographs.** None were downloaded. The pages use illustrations authored in the repository
  (`scripts/build-illustrations.mjs`) and `public/images/ATTRIBUTION.md` says so. `npm run images`
  converts photographs to responsive WebP when they are listed in `scripts/images.json`.
* **Framer Motion** is not used: the site has no animation that needs it, and it would add weight.
* **shadcn/ui** is used as a pattern (Radix primitives, class-variance-authority, tailwind-merge)
  with components written in the repository, not generated by the CLI.
* **Lint.** There is no ESLint configuration yet; the type check and the tests run. CI and lint
  belong to Phase 12.
* **Server rendering.** The site is a single page application. Crawlers that run JavaScript see the
  per-page titles and metadata; there is no prerendering.

## Known limits

* The access token is in memory, so a reload restores the session from the refresh cookie on the
  login and workspace pages only.
* Chart rendering is not covered by jsdom tests (they stub the chart); the Playwright tests check
  that the chart's SVG is drawn.
