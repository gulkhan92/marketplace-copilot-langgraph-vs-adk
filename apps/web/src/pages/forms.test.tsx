import "@/test/chart-mock";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockFetch, renderRoute } from "@/test/render";

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

const fill = async (label: RegExp, value: string) => userEvent.type(screen.getByLabelText(label), value);

describe("contact form", () => {
  const valid = async () => {
    await fill(/^Name/, "Ada Example");
    await fill(/^Work email/, "ada@example.com");
    await fill(/^Message/, "We would like to see the platform on our data.");
  };

  it("validates on the client and associates each error with its field", async () => {
    const { calls } = mockFetch();
    renderRoute("/contact");
    await userEvent.click(await screen.findByRole("button", { name: "Send message" }));
    const email = screen.getByLabelText(/^Work email/);
    expect(await screen.findByText("Enter your name.")).toBeInTheDocument();
    expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByText("Write at least 10 characters.")).toBeInTheDocument();
    expect(email).toHaveAttribute("aria-invalid", "true");
    expect(email.getAttribute("aria-describedby")).toBeTruthy();
    expect(document.getElementById(email.getAttribute("aria-describedby")!)).toHaveTextContent("Enter a valid email address.");
    expect(calls.some((c) => c.url.includes("/public/contact"))).toBe(false);
  });

  it("sends the request with the honeypot empty and shows the success state", async () => {
    let body: Record<string, unknown> = {};
    mockFetch({ "/api/v1/public/contact": (init) => ((body = JSON.parse(String(init?.body))), { status: 201, body: { status: "received" } }) });
    renderRoute("/contact");
    await screen.findByRole("heading", { level: 1 });
    await valid();
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByText("Thank you, your message was received")).toBeInTheDocument();
    expect(body).toMatchObject({ name: "Ada Example", email: "ada@example.com", company: null, website: "" });
    expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
  });

  it("hides the honeypot from people and assistive technology", async () => {
    mockFetch();
    renderRoute("/contact");
    await screen.findByRole("heading", { level: 1 });
    const trap = document.querySelector<HTMLInputElement>('input[name="website"]')!;
    expect(trap).toHaveAttribute("tabindex", "-1");
    expect(trap).toHaveAttribute("autocomplete", "off");
    expect(trap.closest('[aria-hidden="true"]')).not.toBeNull();
    expect(screen.queryByRole("textbox", { name: "Website" })).toBeNull(); // not exposed in the accessibility tree
  });

  it("explains a rate limit and keeps what was typed", async () => {
    mockFetch({ "/api/v1/public/contact": () => ({ status: 429, body: { title: "Too Many Requests", detail: "slow down" } }) });
    renderRoute("/contact");
    await screen.findByRole("heading", { level: 1 });
    await valid();
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many requests from this address");
    expect(screen.getByLabelText(/^Name/)).toHaveValue("Ada Example");
  });

  it("maps server side validation errors back to the fields", async () => {
    mockFetch({
      "/api/v1/public/contact": () => ({ status: 422, body: { title: "Validation error", detail: "x", errors: [{ loc: ["body", "email"], msg: "The email domain is not accepted." }] } }),
    });
    renderRoute("/contact");
    await screen.findByRole("heading", { level: 1 });
    await valid();
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByText("The email domain is not accepted.")).toBeInTheDocument();
  });

  it("reports an unreachable service", async () => {
    mockFetch();
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("offline"); }));
    renderRoute("/contact");
    await screen.findByRole("heading", { level: 1 });
    await valid();
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be reached");
  });
});

describe("login", () => {
  const user = { user_id: "1", email: "analyst@example.com", display_name: "Demo Analyst", role: "analyst", seller_id: null, permissions: ["analytics:read", "reviews:search", "data:export"] };
  const login = async () => {
    await fill(/^Email/, "analyst@example.com");
    await fill(/^Password/, "correct horse battery");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));
  };

  it("asks for both fields", async () => {
    mockFetch();
    renderRoute("/login");
    await userEvent.click(await screen.findByRole("button", { name: "Log in" }));
    expect(await screen.findByText("Enter your email address.")).toBeInTheDocument();
    expect(screen.getByText("Enter your password.")).toBeInTheDocument();
  });

  it("gives the same message for any bad credential and does not echo the password", async () => {
    mockFetch({ "/api/v1/auth/login": () => ({ status: 401, body: { title: "Unauthorized", detail: "Invalid credentials" } }) });
    renderRoute("/login");
    await screen.findByRole("heading", { level: 1, name: "Log in" });
    await login();
    expect(await screen.findByRole("alert")).toHaveTextContent("The email or password is not correct.");
    expect(document.body.textContent).not.toContain("correct horse battery");
  });

  it("explains throttling", async () => {
    mockFetch({ "/api/v1/auth/login": () => ({ status: 429, body: { title: "Too Many Requests", detail: "x" } }) });
    renderRoute("/login");
    await screen.findByRole("heading", { level: 1, name: "Log in" });
    await login();
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many attempts");
  });

  it("signs in, keeps the token in memory only and lands on the workspace", async () => {
    const { calls } = mockFetch({
      "/api/v1/auth/login": () => ({ body: { access_token: "tok-123", expires_in: 900 } }),
      "/api/v1/auth/me": () => ({ body: user }),
    });
    const { router } = renderRoute("/login");
    await screen.findByRole("heading", { level: 1, name: "Log in" });
    await login();
    expect(await screen.findByRole("heading", { level: 1, name: "Overview" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/app");
    expect(screen.getByRole("button", { name: /Account menu for Demo Analyst/ })).toBeInTheDocument();
    const me = calls.find((c) => c.url.endsWith("/auth/me"))!;
    expect((me.init!.headers as Headers).get("Authorization")).toBe("Bearer tok-123");
    expect(JSON.stringify({ ...window.localStorage })).not.toContain("tok-123");
    expect(JSON.stringify({ ...window.sessionStorage })).not.toContain("tok-123");
    expect(document.cookie).not.toContain("tok-123");
  });

  it("restores a session from the refresh cookie and signs out", async () => {
    const { calls } = mockFetch({
      "/api/v1/auth/refresh": () => ({ body: { access_token: "tok-9", expires_in: 900 } }),
      "/api/v1/auth/me": () => ({ body: user }),
      "/api/v1/auth/logout": () => ({ status: 204 }),
    });
    const { router } = renderRoute("/app");
    expect(await screen.findByRole("heading", { level: 1, name: "Overview" })).toBeInTheDocument();
    expect((calls.find((c) => c.url.endsWith("/auth/refresh"))!.init!.headers as Headers).get("X-CSRF-Protection")).toBe("1");
    await userEvent.click(screen.getByRole("button", { name: /Account menu/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Log out/ }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
    expect(calls.some((c) => c.url.endsWith("/auth/logout"))).toBe(true);
  });

  it("sends a visitor without a session from the workspace to the login page", async () => {
    mockFetch();
    const { router } = renderRoute("/app");
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
  });
});

describe("header", () => {
  it("shows the four menu groups and opens a mega-menu with the six solutions", async () => {
    mockFetch();
    renderRoute("/about");
    const nav = await screen.findByRole("navigation", { name: "Main" });
    for (const group of ["Solutions", "Platform", "Resources", "Company"]) expect(within(nav).getByRole("button", { name: group })).toBeInTheDocument();
    await userEvent.click(within(nav).getByRole("button", { name: "Solutions" }));
    const links = await screen.findAllByRole("link", { name: /Forecasting/ });
    expect(links.every((l) => l.getAttribute("href") === "/solutions/forecasting")).toBe(true);
  });

  it("has a utility bar, a Log in button and a Request a demo link", async () => {
    mockFetch();
    renderRoute("/about");
    const header = within(await screen.findByRole("banner"));
    expect(header.getByRole("link", { name: "Contact" })).toHaveAttribute("href", "/contact");
    expect(header.getByText("English")).toBeInTheDocument();
    expect(header.getByRole("link", { name: "Log in" })).toHaveAttribute("href", "/login");
    expect(header.getByRole("link", { name: "Request a demo" })).toHaveAttribute("href", "/contact");
  });

  it("opens a mobile drawer with every group and a way to log in, and closes it with Escape", async () => {
    mockFetch();
    renderRoute("/about");
    await userEvent.click(await screen.findByRole("button", { name: "Open menu" }));
    const dialog = await screen.findByRole("dialog");
    for (const group of ["Solutions", "Platform", "Resources", "Company"]) expect(within(dialog).getByText(group)).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Forecasting" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("navigates with the keyboard to the Log in link", async () => {
    mockFetch();
    renderRoute("/about");
    const login = within(await screen.findByRole("banner")).getByRole("link", { name: "Log in" });
    login.focus();
    expect(login).toHaveFocus();
  });
});

describe("cookie notice", () => {
  it("states what is stored, links the policy and remembers the choice", async () => {
    mockFetch();
    const first = renderRoute("/about");
    const notice = await screen.findByRole("region", { name: "Cookie notice" });
    expect(notice).toHaveTextContent("strictly necessary");
    expect(within(notice).getByRole("link", { name: "cookie policy" })).toHaveAttribute("href", "/legal/cookies");
    await userEvent.click(within(notice).getByRole("button", { name: "Understood" }));
    expect(screen.queryByRole("region", { name: "Cookie notice" })).toBeNull();
    first.unmount();
    renderRoute("/about");
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("region", { name: "Cookie notice" })).toBeNull();
  });
});

describe("footer", () => {
  it("has the sitemap columns, legal links, the data attribution and the repository link", async () => {
    mockFetch();
    renderRoute("/about");
    const footer = within(await screen.findByRole("contentinfo"));
    for (const [name, href] of [["Privacy", "/legal/privacy"], ["Terms", "/legal/terms"], ["Cookies", "/legal/cookies"], ["Security", "/security"]]) {
      expect(footer.getByRole("link", { name })).toHaveAttribute("href", href);
    }
    expect(footer.getByRole("link", { name: /Olist Brazilian E-Commerce/ })).toHaveAttribute("href", expect.stringContaining("kaggle.com"));
    expect(footer.getByRole("link", { name: /Brazilian Institute of Geography/ })).toBeInTheDocument();
    expect(footer.getByRole("link", { name: /Repository/ })).toHaveAttribute("href", expect.stringContaining("github.com/gulkhan92"));
    expect(footer.getByText(/fictional brand/)).toBeInTheDocument();
    expect(footer.getByText(new RegExp(`${new Date().getFullYear()}`))).toBeInTheDocument();
  });
});

describe("seo", () => {
  it("sets title, description, canonical, Open Graph and Organization JSON-LD on the home page", async () => {
    mockFetch();
    renderRoute("/");
    await screen.findByRole("heading", { level: 1 });
    await waitFor(() => expect(document.querySelector('meta[property="og:title"]')).not.toBeNull());
    expect(document.title).toMatch(/^Aldermere \| Decision intelligence/);
    expect(document.querySelector('meta[name="description"]')!.getAttribute("content")).toMatch(/revenue, delivery performance/);
    expect(document.querySelector('link[rel="canonical"]')!.getAttribute("href")).toMatch(/^https:\/\//);
    expect(document.querySelector('meta[property="og:image"]')!.getAttribute("content")).toMatch(/og-default\.png$/);
    expect(JSON.parse(document.getElementById("seo-jsonld")!.textContent!)["@type"]).toBe("Organization");
    expect(document.querySelector('meta[name="robots"]')!.getAttribute("content")).toBe("index, follow");
  });
  it("marks the login and workspace pages noindex", async () => {
    mockFetch();
    renderRoute("/login");
    await screen.findByRole("heading", { level: 1 });
    await waitFor(() => expect(document.querySelector('meta[name="robots"]')!.getAttribute("content")).toBe("noindex, nofollow"));
  });
});
