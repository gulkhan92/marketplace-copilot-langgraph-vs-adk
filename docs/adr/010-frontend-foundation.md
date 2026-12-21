# ADR 010: Frontend foundation

Status: accepted (Phase 9)

## Context

The public website is the first thing anyone sees, and the plan asks for a corporate look, a visible
Log in entry point, accessibility, SEO and speed. The content must describe only what exists.

## Decisions

1. **A single page application with route level code splitting.** The home page is in the entry
   chunk, every other page is a chunk, and the chart library (about 190 KB gzipped) and the article
   bodies load only where needed. The chart library additionally waits until its chart is near the
   viewport, which took the home page from 89 to 100 in Lighthouse performance.
2. **Design tokens as CSS variables, mapped into Tailwind.** The same variables drive the light
   public theme and the dark application theme. A test reads the CSS and asserts WCAG contrast for
   every pair, so contrast is a property of the tokens and not of each page.
3. **Authored illustrations instead of photographs.** Photographs would need a download source, a
   licence check and attribution for each, and could not be obtained here. Authored SVG is
   licence-free, tiny, sharp at every size and carries no people. The conversion pipeline exists for
   when photographs are added.
4. **Data sections state their own absence.** The statistics band shows a skeleton then either the
   numbers or "unavailable". The Framework Lab reads the published benchmark summary and renders
   according to its `kind`. A page never fills a gap with a plausible figure.
5. **The session is restored only where it matters.** Public pages make no authentication request,
   which removes a 401 from every page load (and from the console), and the token never touches
   storage.
6. **Article metadata from a build-time index.** A small Vite plugin reads the frontmatter and word
   counts so the site chrome can list the articles without bundling their bodies. Frontmatter lines
   are JSON values, which are also valid YAML for the MDX compiler.
7. **Browser tests run against the production build with a mocked API.** They prove the pages
   (layout at four widths, axe with contrast, keyboard, layout shift, third-party requests), while
   the API has its own tests.

## Consequences

- Without prerendering, first paint waits for JavaScript. The entry chunk is about 164 KB
  gzipped, and the measured result is acceptable, but a content-heavy public site would eventually
  want static rendering.
- The Framework Lab page mirrors a JSON file; `npm run sync:benchmark` must run before a build
  (the build and test scripts do it).
- Charts in jsdom are stubs, so chart correctness rests on the pure option builders and the browser
  tests.
