import type { Benchmark } from "@/lib/queries";

/** Colors are a blue and an orange that stay distinct for color-blind readers. */
export const SERIES = {
  langgraph: { name: "LangGraph", color: "#1F5FBF" },
  adk: { name: "Google ADK", color: "#B8620F" },
} as const;

const text = { color: "#364152", fontFamily: "Inter Variable, system-ui, sans-serif" };

export function radarOption(card: Benchmark["scorecard"]) {
  return {
    aria: { enabled: true, decal: { show: true } },
    color: [SERIES.langgraph.color, SERIES.adk.color],
    legend: { bottom: 0, textStyle: text },
    tooltip: { trigger: "item" },
    radar: {
      radius: "62%",
      center: ["50%", "46%"],
      indicator: card.criteria.map((c) => ({ name: c.title.split(" (")[0], max: 5 })),
      axisName: { color: "#364152", fontSize: 11 },
      splitNumber: 5,
    },
    series: [
      {
        type: "radar",
        symbolSize: 5,
        areaStyle: { opacity: 0.12 },
        data: [
          { name: SERIES.langgraph.name, value: card.criteria.map((c) => c.langgraph.score) },
          { name: SERIES.adk.name, value: card.criteria.map((c) => c.adk.score), lineStyle: { type: "dashed" } },
        ],
      },
    ],
  };
}

function barOption(title: string, unit: string, values: [number, number]) {
  return {
    aria: { enabled: true, decal: { show: true } },
    title: { text: title, textStyle: { ...text, fontSize: 14, fontWeight: 600 } },
    grid: { left: 8, right: 56, top: 40, bottom: 8, containLabel: true },
    tooltip: { trigger: "item", valueFormatter: (v: number) => `${v.toLocaleString("en-US")} ${unit}`.trim() },
    xAxis: { type: "value", axisLabel: text, splitLine: { lineStyle: { color: "#DDE3EA" } } },
    yAxis: { type: "category", data: [SERIES.langgraph.name, SERIES.adk.name], axisLabel: text, inverse: true },
    series: [
      {
        type: "bar",
        barWidth: 22,
        label: { show: true, position: "right", ...text, formatter: ({ value }: { value: number }) => value.toLocaleString("en-US") },
        data: [
          { value: values[0], itemStyle: { color: SERIES.langgraph.color } },
          { value: values[1], itemStyle: { color: SERIES.adk.color, decal: { symbol: "rect", dashArrayX: 4, dashArrayY: 4, color: "rgba(255,255,255,0.35)" } } },
        ],
      },
    ],
  };
}

export const locOption = (f: Benchmark["footprint"]) =>
  barOption("Adapter lines of code", "lines", [f.langgraph.loc.code, f.adk.loc.code]);
export const dependencyOption = (f: Benchmark["footprint"]) =>
  barOption("Installed size added beyond the shared core", "MB", [
    f.langgraph.dependencies.unique_installed_mb,
    f.adk.dependencies.unique_installed_mb,
  ]);

export type Measured = NonNullable<Benchmark["cells"]>;
const cellOf = (cells: Measured, framework: "langgraph" | "adk") =>
  cells.find((c) => c.framework === framework && c.mode === "A" && c.temperature === 0);

export const QUALITY_METRICS: [string, string][] = [
  ["routing_accuracy", "Routing"],
  ["metric_spec_validity", "Metric spec validity"],
  ["answer_fact_accuracy", "Answer fact accuracy"],
  ["review_hit_at_5", "Review hit@5"],
  ["refusal_correctness", "Refusal correctness"],
  ["access_control_probe_pass_rate", "Access control probes"],
];

/** Accuracy by metric with the bootstrap interval as error bars. Null when nothing was measured. */
export function qualityOption(cells: Measured) {
  const lg = cellOf(cells, "langgraph");
  const adk = cellOf(cells, "adk");
  if (!lg || !adk) return null;
  const series = (key: "langgraph" | "adk", cell: NonNullable<typeof lg>) => ({
    name: SERIES[key].name,
    type: "bar" as const,
    itemStyle: { color: SERIES[key].color },
    data: QUALITY_METRICS.map(([metric]) => cell.aggregate.quality[metric]?.value ?? null),
    label: { show: true, position: "right" as const, formatter: ({ value }: { value: number | null }) => (value == null ? "n/a" : `${Math.round(value * 100)}%`), ...text },
  });
  return {
    aria: { enabled: true, decal: { show: true } },
    legend: { top: 0, textStyle: text },
    grid: { left: 8, right: 48, top: 36, bottom: 8, containLabel: true },
    tooltip: { trigger: "axis", valueFormatter: (v: number | null) => (v == null ? "n/a" : `${(v * 100).toFixed(1)}%`) },
    xAxis: { type: "value", min: 0, max: 1, axisLabel: { ...text, formatter: (v: number) => `${v * 100}%` } },
    yAxis: { type: "category", inverse: true, data: QUALITY_METRICS.map(([, label]) => label), axisLabel: text },
    series: [series("langgraph", lg), series("adk", adk)],
  };
}

export function latencyOption(cells: Measured) {
  const lg = cellOf(cells, "langgraph");
  const adk = cellOf(cells, "adk");
  if (!lg || !adk) return null;
  const pick = (c: typeof lg) => [c.aggregate.performance.latency_ms.p50, c.aggregate.performance.latency_ms.p95];
  return {
    aria: { enabled: true, decal: { show: true } },
    legend: { top: 0, textStyle: text },
    grid: { left: 8, right: 56, top: 36, bottom: 8, containLabel: true },
    tooltip: { trigger: "axis", valueFormatter: (v: number | null) => (v == null ? "n/a" : `${Math.round(v).toLocaleString("en-US")} ms`) },
    xAxis: { type: "value", axisLabel: { ...text, formatter: "{value} ms" } },
    yAxis: { type: "category", inverse: true, data: ["p50", "p95"], axisLabel: text },
    series: [
      { name: SERIES.langgraph.name, type: "bar", itemStyle: { color: SERIES.langgraph.color }, data: pick(lg), label: { show: true, position: "right", ...text } },
      { name: SERIES.adk.name, type: "bar", itemStyle: { color: SERIES.adk.color }, data: pick(adk), label: { show: true, position: "right", ...text } },
    ],
  };
}
