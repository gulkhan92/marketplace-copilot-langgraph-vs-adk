import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiFetch } from "./api";
import { formatCompact, formatInt, formatLongDate, formatMonthYear, readingMinutes } from "./format";
import { absoluteUrl, pageTitle } from "./seo";

afterEach(() => vi.unstubAllGlobals());

describe("format", () => {
  it("formats numbers and calendar dates without time zone shifts", () => {
    expect(formatInt(99441)).toBe("99,441");
    expect(formatCompact(40977)).toBe("41K");
    expect(formatMonthYear("2016-09-04")).toBe("Sep 2016");
    expect(formatLongDate("2018-10-17")).toBe("October 17, 2018");
    expect(formatMonthYear("bad")).toBe("bad");
    expect(readingMinutes(1100)).toBe(5);
    expect(readingMinutes(10)).toBe(1);
  });
  it("builds titles and canonical urls", () => {
    expect(pageTitle("Security")).toBe("Security | Aldermere");
    expect(pageTitle()).toContain("Decision intelligence");
    expect(absoluteUrl("/")).not.toMatch(/\/$/);
    expect(absoluteUrl("/about")).toMatch(/\/about$/);
  });
});

describe("apiFetch", () => {
  const reply = (status: number, body: unknown, headers: Record<string, string> = {}) =>
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status, headers })));

  it("returns JSON, sends credentials and the bearer token", async () => {
    const fn = vi.fn(async () => new Response(JSON.stringify({ ok: 1 }), { status: 200 }));
    vi.stubGlobal("fetch", fn);
    expect(await apiFetch("/x", { method: "POST", body: "{}" }, "tok")).toEqual({ ok: 1 });
    const init = (fn.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(init.credentials).toBe("include");
    expect((init.headers as Headers).get("Authorization")).toBe("Bearer tok");
    expect((init.headers as Headers).get("Content-Type")).toBe("application/json");
  });
  it("turns a problem document into an ApiError with field messages and Retry-After", async () => {
    reply(422, { title: "Validation error", detail: "bad", errors: [{ loc: ["body", "email"], msg: "invalid" }] }, { "Retry-After": "30" });
    const error = (await apiFetch("/x").catch((e) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect([error.status, error.fields, error.retryAfter]).toEqual([422, { email: "invalid" }, 30]);
  });
  it("reports a network failure in plain words", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("failed"); }));
    await expect(apiFetch("/x")).rejects.toMatchObject({ status: 0, message: expect.stringContaining("could not be reached") });
  });
  it("handles 204 and non-JSON errors", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));
    expect(await apiFetch("/x")).toBeUndefined();
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<html>", { status: 502, statusText: "Bad Gateway" })));
    await expect(apiFetch("/x")).rejects.toMatchObject({ status: 502, title: "Bad Gateway" });
  });
});
