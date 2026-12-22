import type { Criterion } from "@/lib/queries";
import { baseOption, baseOptionWith, categoryAxis, FONT, valueAxis, type Tokens } from "../charts/theme";
import { formatDecimal, formatNumber, formatPercent } from "../format";
import type { Weights } from "./scorecard";

export type LabCategory = { category: string; n: number; route_ok: number | null; answer_fact_ok: number | null; probe_ok: number | null; failed: number };

const FRAMEWORKS = [
  { key: "langgraph", name: "LangGraph" },
  { key: "adk", name: "Google ADK" },
] as const;

export function scorecardRadarOption(criteria: Criterion[], weights: Weights, t: Tokens) {
  const base = baseOptionWith(t, true);
  return {
    ...base,
    tooltip: { ...base.tooltip, trigger: "item" },
    radar: {
      radius: "62%",
      center: ["50%", "52%"],
      indicator: criteria.map((c) => ({ name: `${c.title.split(" (")[0]}${(weights[c.key] ?? 1) === 0 ? " (weight 0)" : ""}`, max: 5 })),
      axisName: { color: t.textMuted, fontSize: 10, fontFamily: FONT },
      splitLine: { lineStyle: { color: t.grid } },
      splitArea: { show: false },
      axisLine: { lineStyle: { color: t.grid } },
    },
    series: [
      {
        type: "radar",
        symbolSize: 5,
        areaStyle: { opacity: 0.1 },
        data: FRAMEWORKS.map((f, i) => ({
          name: f.name,
          value: criteria.map((c) => c[f.key].score),
          itemStyle: { color: t.palette[i] },
          lineStyle: { width: 2, type: i === 1 ? "dashed" : "solid" },
        })),
      },
    ],
  };
}

const pct = (v: number | null) => (v === null ? null : Math.round(v * 1000) / 10);

export function categoryAccuracyOption(categories: LabCategory[], t: Tokens) {
  const base = baseOptionWith(t, true);
  const series = [
    { name: "Route correct", key: "route_ok" as const },
    { name: "Answer facts correct", key: "answer_fact_ok" as const },
    { name: "Probe passed", key: "probe_ok" as const },
  ];
  return {
    ...base,
    tooltip: { ...base.tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: unknown) => (typeof v === "number" ? `${v.toFixed(1)}%` : "not scored") },
    xAxis: categoryAxis(t, categories.map((c) => `${c.category.replace(/_/g, " ")} (${c.n})`), undefined, { axisLabel: { color: t.textMuted, fontFamily: FONT, fontSize: 10, interval: 0, width: 90, overflow: "break" } }),
    yAxis: valueAxis(t, "Share correct (%)", (v: number) => `${v}%`, { min: 0, max: 100 }),
    series: series.map((s) => ({ name: s.name, type: "bar", data: categories.map((c) => pct(c[s.key])), barMaxWidth: 18 })),
  };
}

export function latencyHistogramOption(values: number[], t: Tokens, marks: { p50: number | null; p95: number | null }) {
  const sorted = [...values].sort((a, b) => a - b);
  const max = sorted.length ? sorted[sorted.length - 1]! : 0;
  const bins = 12;
  const width = Math.max(1, Math.ceil((max || 1) / bins / 100) * 100);
  const counts = new Array<number>(bins + 1).fill(0);
  for (const v of sorted) counts[Math.min(bins, Math.floor(v / width))]! += 1;
  const labels = counts.map((_, i) => (i === bins ? `${(i * width) / 1000}+` : `${(i * width) / 1000}`));
  const markIndex = (v: number | null) => (v === null ? null : Math.min(bins, Math.floor(v / width)));
  const base = baseOption(t);
  const lines = [
    marks.p50 !== null ? { name: `Median ${formatDecimal(marks.p50 / 1000, 2)} s`, xAxis: markIndex(marks.p50)! } : null,
    marks.p95 !== null ? { name: `P95 ${formatDecimal(marks.p95 / 1000, 2)} s`, xAxis: markIndex(marks.p95)! } : null,
  ].filter((m): m is { name: string; xAxis: number } => !!m);
  return {
    ...base,
    legend: undefined,
    tooltip: { ...base.tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: unknown) => `${formatNumber(v as number)} runs` },
    xAxis: categoryAxis(t, labels, "Latency (seconds)"),
    yAxis: valueAxis(t, "Runs (count)", (v: number) => String(v)),
    series: [{ type: "bar", data: counts, barCategoryGap: "8%", markLine: lines.length ? { symbol: "none", lineStyle: { type: "dashed", color: t.palette[1] }, label: { color: t.text, fontFamily: FONT, fontSize: 11, formatter: "{b}" }, data: lines } : undefined }],
  };
}

export const formatRate = (v: number | null) => formatPercent(v, 0);
