import AxeBuilder from "@axe-core/playwright";
import { expect, mockApi, PUBLIC_PATHS, test } from "./fixtures";

const WIDTHS = [360, 768, 1280, 1920];
const INDEXED = PUBLIC_PATHS.filter((p) => p !== "/no-such-page");

test.describe("Log in is reachable from every page", () => {
  for (const path of PUBLIC_PATHS) {
    test(`${path}`, async ({ page }) => {
      await page.goto(path);
      const login = page.getByRole("banner").getByRole("link", { name: "Log in" });
      await expect(login).toBeVisible();
      await login.click();
      await expect(page).toHaveURL(/\/login$/);
      await expect(page.getByRole("heading", { level: 1, name: "Log in" })).toBeVisible();
    });
  }
});

test.describe("responsive from 360 px to 1920 px", () => {
  for (const width of WIDTHS) {
    test(`no horizontal scroll and a visible h1 at ${width} px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      for (const path of PUBLIC_PATHS) {
        await page.goto(path);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        expect(overflow, `${path} overflows by ${overflow}px at ${width}px`).toBeLessThanOrEqual(0);
        const tooWide = await page.evaluate(() => [...document.querySelectorAll("img, svg")].filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1).length);
        expect(tooWide, `${path} has media wider than the viewport`).toBe(0);
      }
    });
  }

  test("content is capped at 1280 px on a wide screen", async ({ page }) => {
    await page.setViewportSize({ width: 1920, height: 1000 });
    await page.goto("/about");
    const width = await page.locator("main .container-page").first().evaluate((e) => e.getBoundingClientRect().width);
    expect(width).toBeLessThanOrEqual(1280);
  });

  test("the desktop menu is replaced by a drawer on a phone", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 });
    await page.goto("/");
    await expect(page.getByRole("navigation", { name: "Main" })).toBeHidden();
    await page.getByRole("button", { name: "Open menu" }).click();
    const drawer = page.getByRole("dialog");
    await expect(drawer.getByRole("link", { name: "Forecasting" })).toBeVisible();
    await drawer.getByRole("link", { name: "Forecasting" }).click();
    await expect(page).toHaveURL(/\/solutions\/forecasting$/);
    await expect(page.getByRole("dialog")).toHaveCount(0);
  });
});

test.describe("accessibility (axe, including color contrast)", () => {
  for (const [name, size] of [["desktop", { width: 1280, height: 900 }], ["phone", { width: 360, height: 800 }]] as const) {
    for (const path of PUBLIC_PATHS) {
      test(`${name} ${path}`, async ({ page }) => {
        await page.setViewportSize(size);
        await page.goto(path);
        await page.getByRole("heading", { level: 1 }).first().waitFor();
        if (path === "/framework-lab") await page.getByText("Qualitative scorecard").first().waitFor();
        await page.getByRole("button", { name: "Understood" }).click().catch(() => {});
        const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
        expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`)).toEqual([]);
      });
    }
  }
});

test.describe("keyboard", () => {
  test("the first Tab stop is the skip link, which moves focus to main", async ({ page }) => {
    await page.goto("/about");
    await page.keyboard.press("Tab");
    const skip = page.getByRole("link", { name: "Skip to main content" });
    await expect(skip).toBeFocused();
    await expect(skip).toBeVisible();
    await page.keyboard.press("Enter");
    await expect(page.locator("main")).toBeFocused();
  });

  test("the mega-menu opens from the keyboard and closes with Escape", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/about");
    const trigger = page.getByRole("button", { name: "Solutions" });
    await trigger.focus();
    await page.keyboard.press("Enter");
    const item = page.getByRole("banner").getByRole("link", { name: /Revenue and Growth Analytics/ });
    await expect(item).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(item).toBeHidden();
  });

  test("focus is visible", async ({ page }) => {
    await page.goto("/about");
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    const outline = await page.evaluate(() => getComputedStyle(document.activeElement!).outlineStyle);
    expect(outline).not.toBe("none");
  });
});

test.describe("performance hygiene", () => {
  test("no layout shift worth noticing on the home page", async ({ page }) => {
    await page.addInitScript(() => {
      (window as unknown as { __cls: number }).__cls = 0;
      new PerformanceObserver((list) => {
        for (const e of list.getEntries() as unknown as { hadRecentInput: boolean; value: number }[]) if (!e.hadRecentInput) (window as unknown as { __cls: number }).__cls += e.value;
      }).observe({ type: "layout-shift", buffered: true });
    });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/");
    await page.getByText("99,441").waitFor();
    await page.mouse.wheel(0, 4000);
    await page.waitForTimeout(800);
    const cls = await page.evaluate(() => (window as unknown as { __cls: number }).__cls);
    expect(cls).toBeLessThan(0.1);
  });

  test("makes no request to another origin", async ({ page }) => {
    const hosts = new Set<string>();
    page.on("request", (r) => hosts.add(new URL(r.url()).host));
    for (const path of ["/", "/framework-lab", "/resources/compiling-metric-queries"]) {
      await page.goto(path);
      await page.waitForLoadState("networkidle");
    }
    expect([...hosts]).toEqual(["localhost:4173"]);
  });

  test("the chart library and article bodies load only on the pages that need them", async ({ page }) => {
    const files: string[] = [];
    page.on("request", (r) => files.push(new URL(r.url()).pathname));
    await page.goto("/about");
    await page.waitForLoadState("networkidle");
    expect(files.filter((f) => /\/assets\/(Chart|compiling|hybrid|row-level|langgraph)/.test(f))).toEqual([]);
    await page.goto("/resources/compiling-metric-queries");
    await page.getByText("Compiling metric queries").first().waitFor();
    await page.waitForLoadState("networkidle");
    expect(files.some((f) => /\/assets\/compiling-metric-queries/.test(f))).toBe(true);
    expect(files.some((f) => /\/assets\/hybrid-retrieval/.test(f))).toBe(false);
  });

  test("images have alt text, dimensions and lazy loading below the fold", async ({ page }) => {
    await page.goto("/");
    await page.locator("img").nth(4).waitFor({ state: "attached" });
    const images = await page.$$eval("img", (els) => els.map((e) => ({ alt: e.getAttribute("alt"), w: e.getAttribute("width"), h: e.getAttribute("height"), lazy: e.loading, y: e.getBoundingClientRect().top })));
    expect(images.length).toBeGreaterThan(3);
    for (const i of images) {
      expect(i.alt).not.toBeNull();
      expect(i.w && i.h).toBeTruthy();
      if (i.y > 1200) expect(i.lazy).toBe("lazy");
    }
  });

  test("respects reduced motion", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/");
    const duration = await page.evaluate(() => getComputedStyle(document.querySelector("a")!).transitionDuration);
    expect(parseFloat(duration)).toBeLessThan(0.01);
  });
});

test.describe("data driven sections", () => {
  test("the statistics band shows what the API returned and a source line", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByText("99,441")).toBeVisible();
    await expect(page.getByText("Orders analyzed")).toBeVisible();
    await expect(page.getByText(/CC BY-NC-SA 4.0/).first()).toBeVisible();
  });

  test("an unavailable API shows a message, not numbers", async ({ page }) => {
    await mockApi(page, null);
    await page.goto("/");
    await expect(page.getByText("Dataset statistics are unavailable right now.")).toBeVisible();
    await expect(page.getByText("99,441")).toHaveCount(0);
  });

  test("the Framework Lab draws charts from the published summary", async ({ page }) => {
    await page.goto("/framework-lab");
    await expect(page.getByRole("img", { name: /Radar chart of the qualitative scorecard/ }).locator("svg").first()).toBeVisible();
    await expect(page.getByText("Weighted average")).toBeVisible();
  });
});

test.describe("contact and legal", () => {
  test("a visitor can send a message and sees the success state", async ({ page }) => {
    let payload: Record<string, unknown> | null = null;
    await page.route("**/api/v1/public/contact", (route) => {
      payload = route.request().postDataJSON();
      return route.fulfill({ status: 201, json: { status: "received" } });
    });
    await page.goto("/contact");
    await page.getByLabel(/^Name/).fill("Ada Example");
    await page.getByLabel(/^Work email/).fill("ada@example.com");
    await page.getByLabel(/^Message/).fill("We would like to see the platform on our own data.");
    await page.getByRole("button", { name: "Send message" }).click();
    await expect(page.getByText("Thank you, your message was received")).toBeVisible();
    expect(payload).toMatchObject({ name: "Ada Example", website: "" });
  });

  test("the legal pages and the cookie notice agree", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("link", { name: "cookie policy" }).click();
    await expect(page).toHaveURL(/\/legal\/cookies$/);
    await expect(page.getByRole("heading", { level: 1, name: "Cookie policy" })).toBeVisible();
    await expect(page.getByText(/strictly necessary/).first()).toBeVisible();
  });

  test("a missing page shows the not found page with a way home", async ({ page }) => {
    await page.goto("/definitely/not/here");
    await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
    await page.getByRole("link", { name: "Go to the home page" }).click();
    await expect(page).toHaveURL(/\/$/);
  });
});

test.describe("search engines", () => {
  test("sitemap.xml lists every indexed page and robots.txt points to it", async ({ request }) => {
    const sitemap = await (await request.get("/sitemap.xml")).text();
    for (const path of INDEXED.filter((p) => p !== "/login")) {
      expect(sitemap).toContain(path === "/" ? "<loc>https://aldermere.example</loc>" : `${path}</loc>`);
    }
    expect(sitemap).not.toContain("/login");
    const robots = await (await request.get("/robots.txt")).text();
    expect(robots).toContain("Sitemap: https://aldermere.example/sitemap.xml");
  });

  test("the home page carries Open Graph tags and Organization JSON-LD", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator('meta[property="og:title"]')).toHaveAttribute("content", /Aldermere/);
    await expect(page.locator('link[rel="canonical"]')).toHaveAttribute("href", "https://aldermere.example");
    const ld = JSON.parse((await page.locator("#seo-jsonld").textContent()) ?? "{}");
    expect(ld["@type"]).toBe("Organization");
    const og = await page.request.get("/images/og-default.png");
    expect(og.ok()).toBe(true);
  });
});
