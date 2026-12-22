import { describe, expect, it } from "vitest";
import { chartSpecOption } from "./ChartSpecView";
import { diffLines, identical, planDifference } from "./diff";
import { isSafeLink } from "./Markdown";
import { readEvents, SseParser, StreamError } from "./sse";
import { applyEvent, isActive, newTurn, statusText, toMarkdown, type Turn } from "./state";
import { entriesFromRun } from "./TracePanel";
import { tokensFor } from "../charts/theme";
import { biggestGaps, equalWeights, weightedAverages } from "../lab/scorecard";
import { categoryAccuracyOption, latencyHistogramOption, scorecardRadarOption } from "../lab/options";
import type { Criterion } from "@/lib/queries";

const ev = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

describe("event stream parser", () => {
  it("parses events however the chunks are cut", () => {
    const text = ev("token", { text: "Hel" }) + ev("token", { text: "lo" });
    for (let cut = 1; cut < text.length; cut += 7) {
      const parser = new SseParser();
      const events = [...parser.push(text.slice(0, cut)), ...parser.push(text.slice(cut))];
      expect(events.map((e) => (e.data as { text: string }).text)).toEqual(["Hel", "lo"]);
      expect(parser.pending).toBe("");
    }
  });
  it("accepts CRLF, comments, multi-line data and ignores unknown fields", () => {
    const parser = new SseParser();
    const events = parser.push(": keep-alive\r\n\r\nid: 4\r\nevent: answer\r\ndata: {\"a\":\r\ndata: 1}\r\n\r\n");
    expect(events).toEqual([{ event: "answer", data: { a: 1 } }]);
  });
  it("reports malformed data instead of throwing, and a cut stream as pending", () => {
    const parser = new SseParser();
    expect(parser.push("event: x\ndata: {nope\n\n")).toEqual([{ event: "malformed", data: "{nope" }]);
    parser.push("event: token\ndata: {\"text\": \"par");
    expect(parser.pending).toContain("par");
  });
});

describe("reading a response", () => {
  const streamOf = (chunks: string[], error?: Error) =>
    new Response(
      new ReadableStream({
        start(c) {
          const enc = new TextEncoder();
          chunks.forEach((x) => c.enqueue(enc.encode(x)));
          error ? c.error(error) : c.close();
        },
      }),
      { status: 200 },
    );
  it("delivers events in order", async () => {
    const seen: string[] = [];
    await readEvents(streamOf([ev("a", 1), ev("b", 2)]), (e) => seen.push(e.event));
    expect(seen).toEqual(["a", "b"]);
  });
  it("turns an HTTP problem into a StreamError with the detail and Retry-After", async () => {
    const response = new Response(JSON.stringify({ detail: "Wait a moment." }), { status: 429, headers: { "Retry-After": "7" } });
    await expect(readEvents(response, () => undefined)).rejects.toMatchObject({ kind: "http", status: 429, retryAfter: 7, message: "Wait a moment." });
  });
  it("tells a cut connection from a clean end", async () => {
    await expect(readEvents(streamOf(["event: token\ndata: {\"te"]), () => undefined)).rejects.toMatchObject({ kind: "cut" });
    await expect(readEvents(streamOf([ev("a", 1)], new TypeError("boom")), () => undefined)).rejects.toBeInstanceOf(StreamError);
  });
  it("ends quietly when the caller aborts", async () => {
    const controller = new AbortController();
    controller.abort();
    await expect(readEvents(streamOf([], new DOMException("x", "AbortError")), () => undefined, controller.signal)).resolves.toBeUndefined();
  });
});

describe("turn state", () => {
  const run = (events: [string, Record<string, unknown>][], from: Turn = newTurn("t", "q", "langgraph", "A")) => events.reduce((t, [n, d]) => applyEvent(t, n, d), from);
  const trace = (over: Record<string, unknown>) => ({ seq: 1, type: "llm", name: "supervisor", node: null, duration_ms: 5, tokens_in: 10, tokens_out: 2, ok: true, detail: {}, ...over });

  it("moves from queued to running to done and collects the answer, charts and citations", () => {
    let t = run([["queued", { position: 2, ahead: 1 }]]);
    expect(t.status).toBe("queued");
    expect(statusText(t)).toBe("Waiting for the model server. 1 ahead of you.");
    expect(isActive(t)).toBe(true);
    t = run([["run_started", { run_id: "r1", conversation_id: "c1", model: "m" }], ["step_started", { node: "supervisor_plan" }]], t);
    expect(t).toMatchObject({ status: "running", queue: null, runId: "r1", conversationId: "c1", node: "supervisor_plan" });
    expect(statusText(t)).toBe("Working: supervisor plan.");
    t = run([
      ["token", { text: "Hello " }],
      ["token", { text: "there" }],
      ["answer", { status: "answered", language: "en", markdown: "Hello there", route: [], follow_ups: ["More?"], indicative_only: false, verified: true, plan_source: "llm" }],
      ["chart", { chart: { kind: "line", title: "T", x: "a", y: "b", unit: "integer", points: [] } }],
      ["citations", { citations: [{ review_id: 3, excerpt: "x", language: "pt", score: 1 }] }],
      ["run_finished", { run_id: "r1", status: "finished", metrics: { total_ms: 5 } }],
    ], t);
    expect(t).toMatchObject({ status: "done", text: "Hello there", metrics: { total_ms: 5 } });
    expect(t.charts).toHaveLength(1);
    expect(t.citations[0]!.review_id).toBe(3);
    expect(isActive(t)).toBe(false);
  });
  it("marks tool calls as they start and finish, even when a result arrives first", () => {
    const t = run([["tool_call", { name: "run_metric_query", node: "analytics" }], ["tool_result", { name: "run_metric_query", ok: true, duration_ms: 12, summary: "" }], ["tool_result", { name: "other", ok: false, duration_ms: 1, summary: "boom" }]]);
    expect(t.tools).toEqual([
      { name: "run_metric_query", node: "analytics", done: true, ok: true, duration_ms: 12, summary: "" },
      { name: "other", node: null, done: true, ok: false, duration_ms: 1, summary: "boom" },
    ]);
  });
  it("shows retries and fallbacks as they happen", () => {
    let t = run([["run_started", { run_id: "r", conversation_id: "c", model: "m" }], ["trace", trace({ type: "llm", name: "spec_repair", detail: { attempt: 2 } })]]);
    expect(t.retrying).toBe(true);
    expect(statusText(t)).toContain("Retrying");
    t = run([["trace", trace({ seq: 2, type: "fallback", name: "router" })]], newTurn("t", "q", "adk", "B"));
    expect(t.fallback).toBe(true);
    expect(statusText({ ...t, status: "running" })).toContain("fallback");
  });
  it("ends as refused, clarify, failed or cancelled", () => {
    const answer = (status: string) => ["answer", { status, language: "en", markdown: "x", route: [], follow_ups: [], indicative_only: false, verified: true, plan_source: "guard" }] as [string, Record<string, unknown>];
    expect(run([answer("refused"), ["run_finished", { status: "finished", metrics: {} }]]).status).toBe("refused");
    expect(run([answer("clarify"), ["run_finished", { status: "finished", metrics: {} }]]).status).toBe("clarify");
    expect(run([["needs_input", { type: "clarification" }], ["run_finished", { status: "finished", metrics: {} }]]).status).toBe("clarify");
    expect(run([answer("failed"), ["run_finished", { status: "finished", metrics: {} }]]).status).toBe("failed");
    expect(run([["run_finished", { status: "cancelled", metrics: {} }]]).status).toBe("cancelled");
    const failed = run([["error", { code: "internal_error", message: "The run failed." }]]);
    expect(failed.status).toBe("failed");
    expect(statusText(failed)).toBe("Failed: The run failed.");
  });
  it("ignores events it does not know", () => {
    const t = newTurn("t", "q", "adk", "A");
    expect(applyEvent(t, "something_new", { a: 1 })).toBe(t);
  });
  it("exports the conversation as markdown with the chart values and cited reviews", () => {
    const t = run([
      ["answer", { status: "answered", language: "en", markdown: "Orders: 10", route: [], follow_ups: [], indicative_only: false, verified: true, plan_source: "llm" }],
      ["chart", { chart: { kind: "bar", title: "Orders", x: "month", y: "orders", unit: "integer", points: [{ month: "Aug", orders: 10 }] } }],
      ["citations", { citations: [{ review_id: 5, excerpt: "atrasou", language: "pt", score: 2 }] }],
    ]);
    const md = toMarkdown([t]);
    expect(md).toContain("## q");
    expect(md).toContain("Orders: 10");
    expect(md).toContain("| Aug | 10 |");
    expect(md).toContain("- #5: atrasou");
  });
  it("reads stored steps as trace entries", () => {
    const entries = entriesFromRun({ run_id: "r", conversation_id: null, framework: "adk", mode: "A", model: "m", status: "finished", query: "q", metrics: {}, steps: [{ seq: 1, event_type: "guard", node: null, duration_ms: 3, payload: { name: "input_guard", ok: true, detail: { flags: "" } } }, { seq: 2, event_type: "tool", node: "n", duration_ms: null, payload: {} }] });
    expect(entries[0]).toMatchObject({ type: "guard", name: "input_guard", duration_ms: 3, detail: { flags: "" } });
    expect(entries[1]).toMatchObject({ type: "tool", name: "tool", node: "n", duration_ms: 0 });
  });
});

describe("comparison helpers", () => {
  it("diffs lines and detects identical texts", () => {
    const d = diffLines("a\nb\nc", "a\nx\nc");
    expect(d).toEqual([{ kind: "same", text: "a" }, { kind: "removed", text: "b" }, { kind: "added", text: "x" }, { kind: "same", text: "c" }]);
    expect(identical(diffLines("same", "same"))).toBe(true);
    expect(identical(d)).toBe(false);
    expect(diffLines("", "new").map((l) => l.kind)).toEqual(["removed", "added"]);
  });
  it("compares the workers of two plans", () => {
    expect(planDifference(["analytics"], ["analytics"]).same).toBe(true);
    expect(planDifference(["analytics", "reviews"], ["analytics"])).toEqual({ same: false, onlyA: ["reviews"], onlyB: [] });
  });
});

describe("links in answers", () => {
  it("follows only http, https and mailto", () => {
    for (const ok of ["https://example.com", "http://example.com/a?b=1", "mailto:a@example.com", " HTTPS://EXAMPLE.COM"]) expect(isSafeLink(ok)).toBe(true);
    for (const bad of ["javascript:alert(1)", "data:text/html,x", "//evil.example", "/relative", "vbscript:x", "", undefined]) expect(isSafeLink(bad)).toBe(false);
  });
});

describe("chart from a chart spec", () => {
  const t = tokensFor("dark");
  it("builds a line or bar chart with units in the axis title and formatted values", () => {
    const spec = { kind: "line" as const, title: "GMV by month", x: "month", y: "gmv", unit: "currency_brl", points: [{ month: "2017-01", gmv: 100000 }, { month: "2017-02", gmv: "250000" }, { month: "2017-03", gmv: null }] };
    const line = chartSpecOption(spec, t) as { yAxis: { name: string }; series: { type: string; data: (number | null)[] }[] };
    expect(line.yAxis.name).toBe("gmv (BRL)");
    expect(line.series[0]).toMatchObject({ type: "line", data: [100000, 250000, null] });
    expect((chartSpecOption({ ...spec, kind: "bar", unit: "integer" }, t) as { series: { type: string }[]; yAxis: { name: string } }).yAxis.name).toBe("gmv (count)");
  });
});

describe("scorecard weights", () => {
  const score = (n: number) => ({ score: n, justification: "", evidence: [] });
  const criteria: Criterion[] = [
    { key: "a", title: "Alpha (x)", weight: 1, langgraph: score(5), adk: score(3) },
    { key: "b", title: "Beta (y)", weight: 1, langgraph: score(2), adk: score(4) },
  ];
  it("averages with equal weights by default and follows the weights", () => {
    const eq = equalWeights(criteria);
    expect(weightedAverages(criteria, eq)).toEqual({ langgraph: 3.5, adk: 3.5 });
    const t = weightedAverages(criteria, { a: 3, b: 1 });
    expect(t.langgraph).toBeCloseTo(4.25);
    expect(t.adk).toBeCloseTo(3.25);
  });
  it("gives no total when every weight is zero, and ignores negative weights", () => {
    expect(weightedAverages(criteria, { a: 0, b: 0 })).toEqual({ langgraph: null, adk: null });
    expect(weightedAverages(criteria, { a: -4, b: 1 })).toEqual({ langgraph: 2, adk: 4 });
  });
  it("names the criteria that decide the result under the chosen weights", () => {
    expect(biggestGaps(criteria, { a: 1, b: 3 }, 1)).toEqual([{ key: "b", title: "Beta (y)", gap: -6 }]);
    expect(biggestGaps(criteria.map((c) => ({ ...c, adk: c.langgraph })), {})).toEqual([]);
  });
  it("builds the radar, accuracy and latency charts", () => {
    const t = tokensFor("light");
    const radar = scorecardRadarOption(criteria, { a: 0, b: 1 }, t) as { radar: { indicator: { name: string }[] }; series: { data: { value: number[] }[] }[] };
    expect(radar.radar.indicator[0]!.name).toBe("Alpha (weight 0)");
    expect(radar.series[0]!.data[1]!.value).toEqual([3, 4]);
    const acc = categoryAccuracyOption([{ category: "simple_metric", n: 4, route_ok: 0.75, answer_fact_ok: null, probe_ok: null, failed: 0 }], t) as { series: { data: (number | null)[] }[] };
    expect(acc.series.map((s) => s.data[0])).toEqual([75, null, null]);
    const hist = latencyHistogramOption([100, 150, 900, 2500], t, { p50: 525, p95: 2500 }) as { series: { data: number[] }[]; xAxis: { name: string } };
    expect(hist.series[0]!.data.reduce((a, b) => a + b, 0)).toBe(4);
    expect(hist.xAxis.name).toBe("Latency (seconds)");
  });
});
