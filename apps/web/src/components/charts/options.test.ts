import { describe, expect, it } from "vitest";
import benchmark from "../../../public/benchmarks/latest.json";
import type { Benchmark } from "@/lib/queries";
import { dependencyOption, latencyOption, locOption, qualityOption, radarOption, SERIES } from "./options";

const data = benchmark as unknown as Benchmark;
const rate = (value: number) => ({ value, n: 10, ci: [value - 0.1, value + 0.1] as [number, number] });
const cell = (framework: "langgraph" | "adk", acc: number) => ({
  framework, mode: "A", temperature: 0,
  aggregate: { quality: { routing_accuracy: rate(acc), answer_fact_accuracy: rate(acc) }, reliability: {}, performance: { latency_ms: { p50: 100, p95: 250, p50_ci: null, n: 5 } } },
});

describe("chart options", () => {
  it("builds a radar with one indicator per criterion scored out of 5", () => {
    const option = radarOption(data.scorecard);
    expect(option.radar.indicator).toHaveLength(16);
    expect(option.radar.indicator.every((i) => i.max === 5)).toBe(true);
    const [lg, adk] = option.series[0].data;
    expect(lg.value).toEqual(data.scorecard.criteria.map((c) => c.langgraph.score));
    expect(adk.value).toHaveLength(16);
    expect(option.aria.enabled).toBe(true);
  });
  it("uses two distinct colors", () => {
    expect(SERIES.langgraph.color).not.toBe(SERIES.adk.color);
  });
  it("plots the footprint from the published numbers, not constants", () => {
    const loc = locOption(data.footprint);
    expect(loc.series[0].data.map((d) => d.value)).toEqual([data.footprint.langgraph.loc.code, data.footprint.adk.loc.code]);
    const size = dependencyOption(data.footprint);
    expect(size.series[0].data[1].value).toBe(data.footprint.adk.dependencies.unique_installed_mb);
  });
  it("returns null for quality and latency when a framework has no measured cell", () => {
    expect(qualityOption([])).toBeNull();
    expect(latencyOption([cell("langgraph", 0.9)] as never)).toBeNull();
  });
  it("maps measured quality and latency for both frameworks", () => {
    const cells = [cell("langgraph", 0.9), cell("adk", 0.8)] as never;
    const quality = qualityOption(cells)!;
    expect(quality.series.map((s) => s.name)).toEqual(["LangGraph", "Google ADK"]);
    expect(quality.series[0].data[0]).toBe(0.9);
    expect(quality.series[0].data.includes(null)).toBe(true); // a metric that was not measured stays empty
    expect(latencyOption(cells)!.series[1].data).toEqual([100, 250]);
  });
});
