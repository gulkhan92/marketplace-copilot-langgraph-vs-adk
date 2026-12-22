/**
 * Pure builders from API data to ECharts options. They hold no state and no colors of their own
 * (colors come from the theme tokens), so they can be unit tested without a DOM.
 * One chart carries one message; units are in axis titles; values use the shared formatters.
 */
import { formatBRL, formatBRLCompact, formatCompactNumber, formatDecimal, formatMetric, formatNumber, formatPercent, formatPeriod, prettyCategory, shortId } from "../format";
import type {
  BreakdownResponse,
  CohortResponse,
  DeliveryInsights,
  FunnelResponse,
  ForecastResponse,
  HeatmapResponse,
  NewRepeatResponse,
  OrdersPerCustomerBin,
  ParetoResponse,
  SentimentTrendResponse,
  TimeseriesResponse,
  TopicsResponse,
} from "../types";
import { axisLabel, baseOption as base, categoryAxis, FONT, timeAxis, valueAxis, type Tokens } from "./theme";

type Pt = { value?: number | null };
const val = (v: number | null | undefined) => (typeof v === "number" ? v : null);
const strong = (text: string) => `<strong>${text}</strong>`;
const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

/** Pattern fills are on only where several categories share one chart and color would be the only cue. */
const baseOption = (t: Tokens, decal = false) => ({ ...base(t), aria: { enabled: true, label: { enabled: false }, decal: { show: decal } } });

// ---------------------------------------------------------------------------------------------
// Revenue
export type Annotation = { index: number; label: string; value: number };

/**
 * Finds the highest point of a series and names it. The Black Friday label is only used when the peak
 * really falls on Black Friday 2017 (the week or month containing 24 November 2017), so an annotation is
 * always backed by the data it sits on.
 */
export function peakAnnotation(points: { period: string; value: number | null }[], grain: string): Annotation | null {
  let best = -1;
  points.forEach((p, i) => {
    if (typeof p.value === "number" && (best < 0 || p.value > (points[best]!.value as number))) best = i;
  });
  if (best < 0) return null;
  const start = points[best]!.period;
  const next = points[best + 1]?.period;
  const end = next ?? (grain === "month" ? `${start.slice(0, 8)}31` : grain === "week" ? start : start);
  const blackFriday = "2017-11-24";
  const containsBf = grain === "day" ? start === blackFriday : start <= blackFriday && blackFriday < (next ?? (grain === "week" ? addDay(start, 7) : end));
  const label = containsBf ? `Peak: Black Friday 2017 (24 Nov)` : `Peak: ${formatPeriod(start, grain)}`;
  return { index: best, label, value: points[best]!.value as number };
}
function addDay(iso: string, days: number) {
  return new Date(new Date(`${iso}T00:00:00Z`).getTime() + days * 86_400_000).toISOString().slice(0, 10);
}

export function revenueTrendOption(ts: TimeseriesResponse, t: Tokens, show: { average: boolean; compare: boolean }) {
  const labels = ts.points.map((p) => formatPeriod(p.period, ts.grain));
  const fmt = (v: number) => formatMetric(v, ts.metric.format, true);
  const peak = peakAnnotation(ts.points, ts.grain);
  const series: object[] = [
    {
      name: ts.metric.label,
      type: "line",
      smooth: false,
      symbol: "circle",
      symbolSize: 5,
      showSymbol: ts.points.length <= 40,
      data: ts.points.map((p) => val(p.value)),
      lineStyle: { width: 2.4 },
      areaStyle: { opacity: 0.12 },
      markPoint: peak
        ? { symbol: "pin", symbolSize: 44, label: { show: false }, data: [{ name: peak.label, coord: [peak.index, peak.value], itemStyle: { color: t.palette[1] } }], tooltip: { formatter: () => esc(peak.label) } }
        : undefined,
    },
  ];
  if (show.average)
    series.push({ name: `${ts.moving_average_window}-${ts.grain} moving average`, type: "line", symbol: "none", data: ts.points.map((p) => val(p.moving_average)), lineStyle: { width: 2, type: "dashed" }, itemStyle: { color: t.palette[2] } });
  if (show.compare && ts.compare !== "none")
    series.push({ name: ts.compare === "previous_year" ? "Previous year" : "Previous period", type: "line", symbol: "diamond", symbolSize: 5, data: ts.points.map((p) => val(p.comparison)), lineStyle: { width: 2, type: "dotted" }, itemStyle: { color: t.palette[3] } });
  return {
    ...baseOption(t),
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", valueFormatter: (v: unknown) => (typeof v === "number" ? formatMetric(v, ts.metric.format) : "n/a") },
    xAxis: timeAxis(t, labels),
    yAxis: valueAxis(t, `${ts.metric.label} (${ts.metric.format === "currency_brl" ? "BRL" : ts.metric.format === "integer" ? "count" : ""})`.replace(" ()", ""), fmt),
    series,
  };
}

export function forecastOption(f: ForecastResponse, t: Tokens) {
  const labels = [...f.history.map((h) => h.period), ...f.forecast.map((p) => p.period)].map((p) => formatPeriod(p, f.grain));
  const n = f.history.length;
  const pad = (rest: (number | null)[]) => [...Array(n).fill(null), ...rest];
  const band = (lo: keyof ForecastResponse["forecast"][number], hi: keyof ForecastResponse["forecast"][number], name: string, opacity: number, stack: string) => [
    { name: `${name} lower`, type: "line", stack, symbol: "none", lineStyle: { opacity: 0 }, data: pad(f.forecast.map((p) => p[lo] as number)), tooltip: { show: false } },
    { name, type: "line", stack, symbol: "none", lineStyle: { opacity: 0 }, areaStyle: { color: t.palette[0], opacity }, data: pad(f.forecast.map((p) => (p[hi] as number) - (p[lo] as number))), tooltip: { show: false } },
  ];
  const lastHistory = f.history[n - 1]?.value ?? null;
  return {
    ...baseOption(t),
    legend: { ...baseOption(t).legend, data: ["Actual", "Forecast (indicative)", "95% interval", "80% interval"] },
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", valueFormatter: (v: unknown) => (typeof v === "number" ? formatBRL(v, true) : "n/a") },
    xAxis: timeAxis(t, labels),
    yAxis: valueAxis(t, `${f.metric.label} (BRL per month)`, formatBRLCompact),
    series: [
      ...band("lower_95", "upper_95", "95% interval", 0.1, "b95"),
      ...band("lower_80", "upper_80", "80% interval", 0.2, "b80"),
      { name: "Actual", type: "line", symbol: "circle", symbolSize: 5, data: [...f.history.map((h) => val(h.value)), ...Array(f.forecast.length).fill(null)], lineStyle: { width: 2.4 } },
      { name: "Forecast (indicative)", type: "line", symbol: "diamond", symbolSize: 7, data: pad([]).concat(f.forecast.map((p) => p.value)).map((v, i) => (i === n - 1 ? lastHistory : v)), lineStyle: { width: 2.4, type: "dashed" }, itemStyle: { color: t.palette[1] } },
    ],
  };
}

export function categoryBarOption(b: BreakdownResponse, t: Tokens) {
  // The grouped remainder ("other") would dwarf the named categories, so it is left out of this chart.
  const rows = b.rows.filter((r) => r.key !== "other").slice(0, 12);
  return {
    ...baseOption(t),
    legend: undefined,
    grid: { left: 8, right: 70, top: 28, bottom: 8, containLabel: true },
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: unknown) => formatBRL(v as number, true) },
    xAxis: valueAxis(t, "GMV (BRL)", formatBRLCompact),
    yAxis: categoryAxis(t, rows.map((r) => prettyCategory(r.label ?? r.key)), undefined, { inverse: true, axisLabel: axisLabel(t, { width: 130, overflow: "truncate" }) }),
    series: [{ type: "bar", data: rows.map((r) => val(r.value)), barMaxWidth: 20, itemStyle: { borderRadius: [0, 3, 3, 0] }, label: { show: true, position: "right", color: t.textMuted, fontFamily: FONT, fontSize: 11, formatter: ({ value }: { value: number }) => formatBRLCompact(value) } }],
  };
}

export function categoryTreemapOption(b: BreakdownResponse, t: Tokens) {
  return {
    ...baseOption(t, true),
    legend: undefined,
    tooltip: { ...baseOption(t).tooltip, formatter: (p: { name: string; value: number; data: { share: number | null } }) => `${strong(esc(p.name))}<br/>${formatBRL(p.value, true)} (${formatPercent(p.data.share)})` },
    series: [
      {
        type: "treemap",
        roam: false,
        nodeClick: false,
        breadcrumb: { show: false },
        top: 8,
        bottom: 8,
        left: 8,
        right: 8,
        label: { show: true, formatter: "{b}", color: "#fff", fontFamily: FONT, fontSize: 11, overflow: "truncate" },
        itemStyle: { borderColor: t.surface, borderWidth: 2, gapWidth: 2 },
        data: b.rows.map((r, i) => ({ name: prettyCategory(r.label ?? r.key), value: r.value ?? 0, share: r.share, itemStyle: { color: t.palette[i % t.palette.length] } })),
      },
    ],
  };
}

export function donutOption(b: BreakdownResponse, t: Tokens) {
  return {
    ...baseOption(t, true),
    legend: { ...baseOption(t).legend, top: "auto", bottom: 0 },
    tooltip: { ...baseOption(t).tooltip, trigger: "item", formatter: (p: { name: string; value: number; percent: number }) => `${strong(esc(p.name))}<br/>${formatBRL(p.value, true)} (${p.percent.toFixed(1)}%)` },
    series: [
      {
        type: "pie",
        radius: ["48%", "72%"],
        center: ["50%", "44%"],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: t.surface, borderWidth: 2 },
        label: { color: t.text, fontFamily: FONT, fontSize: 11, formatter: "{b}\n{d}%" },
        data: b.rows.map((r) => ({ name: prettyCategory(r.label ?? r.key), value: r.value ?? 0 })),
      },
    ],
  };
}

export function installmentsOption(b: BreakdownResponse, t: Tokens) {
  const rows = [...b.rows].sort((a, c) => Number(a.key) - Number(c.key));
  return {
    ...baseOption(t),
    legend: undefined,
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: unknown) => formatNumber(v as number) },
    xAxis: categoryAxis(t, rows.map((r) => r.key), "Number of installments"),
    yAxis: valueAxis(t, "Orders (count)", formatCompactNumber),
    series: [{ type: "bar", data: rows.map((r) => val(r.value)), barMaxWidth: 28, itemStyle: { borderRadius: [3, 3, 0, 0] } }],
  };
}

export function priceFreightOption(price: TimeseriesResponse, freight: TimeseriesResponse, t: Tokens) {
  const labels = price.points.map((p) => formatPeriod(p.period, price.grain));
  return {
    ...baseOption(t, true),
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: unknown) => formatBRL(v as number, true) },
    xAxis: categoryAxis(t, labels, undefined, { axisLabel: axisLabel(t, { hideOverlap: true }) }),
    yAxis: valueAxis(t, "BRL", formatBRLCompact),
    series: [
      { name: "Item price (GMV)", type: "bar", stack: "total", data: price.points.map((p) => val(p.value)), barMaxWidth: 28 },
      { name: "Freight", type: "bar", stack: "total", data: freight.points.map((p) => val(p.value)), barMaxWidth: 28, itemStyle: { color: t.palette[1] } },
    ],
  };
}

export function heatmapOption(h: HeatmapResponse, t: Tokens) {
  const data: [number, number, number][] = [];
  h.matrix.forEach((row, y) => row.forEach((v, x) => data.push([x, y, v])));
  const money = h.metric === "gmv";
  return {
    ...baseOption(t),
    legend: undefined,
    grid: { left: 8, right: 16, top: 8, bottom: 56, containLabel: true },
    tooltip: { ...baseOption(t).tooltip, formatter: (p: { value: [number, number, number] }) => `${strong(`${h.weekdays[p.value[1]]}, ${String(h.hours[p.value[0]]).padStart(2, "0")}:00`)}<br/>${money ? formatBRL(p.value[2], true) : `${formatNumber(p.value[2])} orders`}` },
    xAxis: categoryAxis(t, h.hours.map((x) => String(x).padStart(2, "0")), "Hour of day (America/Sao_Paulo)", { splitArea: { show: false } }),
    yAxis: categoryAxis(t, h.weekdays.map((d) => d.slice(0, 3)), undefined, { inverse: true }),
    visualMap: { min: 0, max: h.max || 1, calculable: false, orient: "horizontal", left: "center", bottom: 0, itemWidth: 12, itemHeight: 160, text: [money ? "BRL" : "Orders", ""], textStyle: { color: t.textMuted, fontFamily: FONT }, inRange: { color: t.scale }, formatter: (v: number) => (money ? formatBRLCompact(v) : formatCompactNumber(v)) },
    series: [{ type: "heatmap", data, itemStyle: { borderColor: t.surface, borderWidth: 1 }, emphasis: { itemStyle: { borderColor: t.text, borderWidth: 1 } } }],
  };
}

export function funnelOption(f: FunnelResponse, t: Tokens) {
  const stages = f.stages;
  return {
    ...baseOption(t),
    legend: undefined,
    grid: { left: 8, right: 90, top: 8, bottom: 8, containLabel: true },
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: unknown) => `${formatNumber(v as number)} orders` },
    xAxis: valueAxis(t, "Orders (count)", formatCompactNumber, { name: "" }),
    yAxis: categoryAxis(t, stages.map((s) => prettyCategory(s.stage)), undefined, { inverse: true }),
    series: [{ type: "bar", data: stages.map((s) => s.orders), barMaxWidth: 26, itemStyle: { borderRadius: [0, 3, 3, 0] }, label: { show: true, position: "right", color: t.textMuted, fontFamily: FONT, fontSize: 11, formatter: ({ dataIndex }: { dataIndex: number }) => `${formatCompactNumber(stages[dataIndex]!.orders)} (${formatPercent(stages[dataIndex]!.share, 0)})` } }],
  };
}

// ---------------------------------------------------------------------------------------------
// Brazil tile map: one tile per state at its approximate place, colored by value. It is a cartogram,
// not a geographic projection, so no geometry file is shipped and small states stay readable.
export const BRAZIL_TILES: Record<string, [number, number]> = {
  RR: [2, 0], AP: [3, 0],
  AM: [1, 1], PA: [3, 1], MA: [4, 1], CE: [5, 1], RN: [6, 1],
  AC: [0, 2], RO: [1, 2], MT: [2, 2], TO: [3, 2], PI: [4, 2], PE: [5, 2], PB: [6, 2],
  MS: [1, 3], DF: [2, 3], GO: [3, 3], BA: [4, 3], SE: [5, 3], AL: [6, 3],
  MG: [3, 4], ES: [4, 4],
  SP: [3, 5], RJ: [4, 5],
  PR: [2, 6], SC: [3, 6],
  RS: [3, 7],
};

export function tileMapOption(b: BreakdownResponse, t: Tokens, kind: { unit: string; format: (v: number) => string; tooltipExtra?: (row: BreakdownResponse["rows"][number]) => string }) {
  const rows = b.rows.filter((r) => BRAZIL_TILES[r.key]);
  const byKey = new Map(rows.map((r) => [r.key, r]));
  const max = Math.max(1, ...rows.map((r) => r.value ?? 0));
  const data = Object.entries(BRAZIL_TILES).map(([code, [x, y]]) => [x, y, byKey.get(code)?.value ?? 0, code]);
  return {
    ...baseOption(t),
    legend: undefined,
    grid: { left: 4, right: 4, top: 4, bottom: 48, containLabel: false },
    tooltip: {
      ...baseOption(t).tooltip,
      formatter: (p: { value: [number, number, number, string] }) => {
        const row = byKey.get(p.value[3]);
        return `${strong(esc(row?.label ?? p.value[3]))} (${p.value[3]})<br/>${kind.format(p.value[2])}${row && kind.tooltipExtra ? `<br/>${kind.tooltipExtra(row)}` : ""}`;
      },
    },
    xAxis: { type: "category", data: [0, 1, 2, 3, 4, 5, 6], show: false },
    yAxis: { type: "category", data: [0, 1, 2, 3, 4, 5, 6, 7], inverse: true, show: false },
    visualMap: { min: 0, max, dimension: 2, seriesIndex: 0, calculable: false, orient: "horizontal", left: "center", bottom: 0, itemWidth: 12, itemHeight: 140, text: [kind.unit, ""], textStyle: { color: t.textMuted, fontFamily: FONT }, inRange: { color: t.scale }, formatter: (v: number) => kind.format(v) },
    series: [
      {
        type: "heatmap",
        data,
        itemStyle: { borderColor: t.surface, borderWidth: 3, borderRadius: 4 },
        label: { show: true, formatter: ({ value }: { value: [number, number, number, string] }) => value[3], fontFamily: FONT, fontWeight: 600, fontSize: 12, color: t.text, textBorderColor: t.surface, textBorderWidth: 3 },
      },
    ],
  };
}

// ---------------------------------------------------------------------------------------------
// Customers
export function newRepeatOption(n: NewRepeatResponse, t: Tokens) {
  const labels = n.points.map((p) => formatPeriod(p.period, n.grain));
  return {
    ...baseOption(t, true),
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", axisPointer: { type: "shadow" } },
    xAxis: categoryAxis(t, labels, undefined, { axisLabel: axisLabel(t, { hideOverlap: true }) }),
    yAxis: [valueAxis(t, "Customers (count)", formatCompactNumber), { ...valueAxis(t, "Repeat rate", (v: number) => formatPercent(v, 1)), splitLine: { show: false }, position: "right" }],
    series: [
      { name: "New customers", type: "bar", stack: "c", data: n.points.map((p) => val(p.new_customers)), barMaxWidth: 28 },
      { name: "Repeat customers", type: "bar", stack: "c", data: n.points.map((p) => val(p.repeat_customers)), barMaxWidth: 28, itemStyle: { color: t.palette[1] } },
      { name: "Repeat rate", type: "line", yAxisIndex: 1, symbol: "diamond", symbolSize: 6, data: n.points.map((p) => val(p.repeat_rate)), lineStyle: { width: 2, type: "dashed" }, itemStyle: { color: t.palette[3] }, tooltip: { valueFormatter: (v: unknown) => formatPercent(v as number) } },
    ],
  };
}

export function cohortOption(c: CohortResponse, t: Tokens) {
  const months = Array.from({ length: c.months + 1 }, (_, i) => i);
  const data: [number, number, number | null][] = [];
  c.cohorts.forEach((row, y) => row.retention.forEach((v, x) => v !== null && data.push([x, y, v])));
  const max = Math.max(0.01, ...data.map((d) => (d[0] === 0 ? 0 : (d[2] as number))));
  return {
    ...baseOption(t),
    legend: undefined,
    grid: { left: 8, right: 16, top: 8, bottom: 60, containLabel: true },
    tooltip: { ...baseOption(t).tooltip, formatter: (p: { value: [number, number, number] }) => `${strong(formatPeriod(c.cohorts[p.value[1]]!.cohort, "month"))} cohort (${formatNumber(c.cohorts[p.value[1]]!.size)} customers)<br/>Month ${p.value[0]}: ${formatPercent(p.value[2], 2)} ordered` },
    xAxis: categoryAxis(t, months.map(String), "Months since first order"),
    yAxis: categoryAxis(t, c.cohorts.map((r) => formatPeriod(r.cohort, "month")), undefined, { inverse: true, axisLabel: axisLabel(t, { hideOverlap: true }) }),
    visualMap: { min: 0, max, calculable: false, orient: "horizontal", left: "center", bottom: 0, itemWidth: 12, itemHeight: 160, text: ["Share of cohort ordering", ""], textStyle: { color: t.textMuted, fontFamily: FONT }, inRange: { color: t.scale }, formatter: (v: number) => formatPercent(v, 1), seriesIndex: 0, dimension: 2 },
    series: [{ type: "heatmap", data: data.map((d) => (d[0] === 0 ? [d[0], d[1], 0, d[2]] : d)).map((d) => ({ value: d.slice(0, 3), itemStyle: d[0] === 0 ? { color: t.surface, borderColor: t.axis } : undefined })), itemStyle: { borderColor: t.surface, borderWidth: 1 }, label: { show: c.cohorts.length <= 12 && c.months <= 12, formatter: ({ value }: { value: [number, number, number] }) => (value[0] === 0 ? "100%" : formatPercent(value[2], 1)), fontFamily: FONT, fontSize: 10, color: t.text } }],
  };
}

export function ordersPerCustomerOption(bins: OrdersPerCustomerBin[], t: Tokens) {
  return {
    ...baseOption(t),
    legend: undefined,
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", axisPointer: { type: "shadow" }, formatter: (p: { dataIndex: number }[]) => { const b = bins[p[0]!.dataIndex]!; return `${strong(`${b.orders}${b.open_ended ? "+" : ""} order${b.orders === 1 ? "" : "s"}`)}<br/>${formatNumber(b.customers)} customers (${formatPercent(b.share, 2)})`; } },
    xAxis: categoryAxis(t, bins.map((b) => (b.open_ended ? `${b.orders}+` : String(b.orders))), "Orders placed by the customer"),
    yAxis: { ...valueAxis(t, "Customers (log scale)", formatCompactNumber), type: "log" as const, min: 1 },
    series: [{ type: "bar", data: bins.map((b) => Math.max(1, b.customers)), barMaxWidth: 40, itemStyle: { borderRadius: [3, 3, 0, 0] }, label: { show: true, position: "top", color: t.textMuted, fontFamily: FONT, fontSize: 11, formatter: ({ dataIndex }: { dataIndex: number }) => formatCompactNumber(bins[dataIndex]!.customers) } }],
  };
}

// ---------------------------------------------------------------------------------------------
// Delivery
export function onTimeTrendOption(ts: { period: string; value: number | null }[], grain: string, t: Tokens) {
  return {
    ...baseOption(t),
    legend: undefined,
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", valueFormatter: (v: unknown) => formatPercent(v as number) },
    xAxis: timeAxis(t, ts.map((p) => formatPeriod(p.period, grain))),
    yAxis: valueAxis(t, "On-time rate (% of delivered orders)", (v: number) => formatPercent(v, 0), { max: 1, min: (v: { min: number }) => Math.max(0, Math.floor(v.min * 20) / 20 - 0.05) }),
    series: [{ name: "On-time rate", type: "line", symbol: "circle", symbolSize: 5, data: ts.map((p) => val(p.value)), lineStyle: { width: 2.4 }, areaStyle: { opacity: 0.1 } }],
  };
}

export function histogramOption(bins: { lower: number; upper: number | null; orders: number }[], t: Tokens, opts: { xName: string; marks?: { name: string; at: number }[]; colorBy?: (lower: number) => string | undefined }) {
  const label = (b: { lower: number; upper: number | null }) => (b.upper === null ? `${b.lower}+` : b.upper - b.lower <= 1 ? String(b.lower) : `${b.lower}–${b.upper}`);
  return {
    ...baseOption(t),
    legend: undefined,
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: unknown) => `${formatNumber(v as number)} orders` },
    xAxis: categoryAxis(t, bins.map(label), opts.xName, { axisLabel: axisLabel(t, { hideOverlap: true }) }),
    yAxis: valueAxis(t, "Orders (count)", formatCompactNumber),
    series: [
      {
        type: "bar",
        barCategoryGap: "8%",
        data: bins.map((b) => ({ value: b.orders, itemStyle: opts.colorBy?.(b.lower) ? { color: opts.colorBy(b.lower) } : undefined })),
        markLine: opts.marks?.length
          ? { symbol: "none", label: { color: t.text, fontFamily: FONT, fontSize: 11, formatter: "{b}" }, lineStyle: { color: t.palette[1], type: "dashed", width: 1.5 }, data: opts.marks.map((m) => ({ name: m.name, xAxis: Math.max(0, bins.findIndex((b) => (b.upper === null ? m.at >= b.lower : m.at >= b.lower && m.at < b.upper))) })) }
          : undefined,
      },
    ],
  };
}

export function stateBoxOption(spread: DeliveryInsights["state_spread"], t: Tokens) {
  const rows = [...spread].sort((a, b) => (a.median ?? 0) - (b.median ?? 0));
  return {
    ...baseOption(t),
    legend: undefined,
    grid: { left: 8, right: 16, top: 28, bottom: 8, containLabel: true },
    tooltip: { ...baseOption(t).tooltip, trigger: "item", formatter: (p: { dataIndex: number }) => { const r = rows[p.dataIndex]!; return `${strong(esc(r.label ?? r.state))} (${formatNumber(r.orders)} orders)<br/>Median ${formatDecimal(r.median)} days<br/>Middle half ${formatDecimal(r.q1)} to ${formatDecimal(r.q3)}<br/>Range ${formatDecimal(r.p05)} to ${formatDecimal(r.p95)} (5th to 95th percentile)`; } },
    xAxis: categoryAxis(t, rows.map((r) => r.state), "Customer state", { axisLabel: axisLabel(t, { interval: 0, rotate: 90, fontSize: 10 }), nameGap: 40 }),
    yAxis: valueAxis(t, "Delivery time (days)", (v: number) => String(v)),
    series: [{ type: "boxplot", data: rows.map((r) => [r.p05, r.q1, r.median, r.q3, r.p95]), itemStyle: { color: "transparent", borderColor: t.palette[0], borderWidth: 1.6 }, boxWidth: [8, 22] }],
  };
}

export function reviewImpactOption(impact: DeliveryInsights["review_impact"], t: Tokens) {
  const shown = impact.filter((b) => b.reviewed_orders > 0);
  return {
    ...baseOption(t),
    legend: undefined,
    grid: { left: 8, right: 60, top: 8, bottom: 8, containLabel: true },
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", axisPointer: { type: "shadow" }, formatter: (p: { dataIndex: number }[]) => { const b = shown[p[0]!.dataIndex]!; return `${strong(esc(b.label))}<br/>Average score ${formatDecimal(b.avg_review_score, 2)} of 5<br/>${formatPercent(b.low_score_share, 0)} scored 1 or 2<br/>${formatNumber(b.reviewed_orders)} reviewed of ${formatNumber(b.orders)} orders`; } },
    xAxis: valueAxis(t, "Average review score (1 to 5)", (v: number) => String(v), { min: 1, max: 5, name: "" }),
    yAxis: categoryAxis(t, shown.map((b) => b.label), undefined, { inverse: true }),
    series: [{ type: "bar", data: shown.map((b) => ({ value: val(b.avg_review_score), itemStyle: { color: b.key.startsWith("late") ? t.negative : b.key.startsWith("early") ? t.positive : t.neutral } })), barMaxWidth: 22, label: { show: true, position: "right", color: t.textMuted, fontFamily: FONT, fontSize: 11, formatter: ({ value }: { value: number }) => formatDecimal(value, 2) } }],
  };
}

export function stateLeagueBars(rows: BreakdownResponse["rows"], t: Tokens) {
  const sorted = [...rows].sort((a, b) => (a.value ?? 0) - (b.value ?? 0)).slice(0, 15);
  return {
    ...baseOption(t),
    legend: undefined,
    grid: { left: 8, right: 56, top: 8, bottom: 8, containLabel: true },
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: unknown) => formatPercent(v as number) },
    xAxis: valueAxis(t, "On-time rate", (v: number) => formatPercent(v, 0), { name: "", max: 1 }),
    yAxis: categoryAxis(t, sorted.map((r) => r.key), undefined),
    series: [{ type: "bar", data: sorted.map((r) => val(r.value)), barMaxWidth: 16, label: { show: true, position: "right", fontFamily: FONT, fontSize: 11, color: t.textMuted, formatter: ({ value }: { value: number }) => formatPercent(value, 0) } }],
  };
}

// ---------------------------------------------------------------------------------------------
// Sellers
export function paretoOption(p: ParetoResponse, t: Tokens) {
  const points = p.points.map((q) => [q.seller_rank_pct * 100, q.cumulative_share * 100]);
  return {
    ...baseOption(t),
    legend: undefined,
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", formatter: (a: { value: [number, number] }[]) => `${strong(`Top ${a[0]!.value[0].toFixed(1)}% of sellers`)}<br/>${a[0]!.value[1].toFixed(1)}% of revenue` },
    xAxis: { ...valueAxis(t, "Sellers ranked by revenue (cumulative % of sellers)", (v: number) => `${v}%`, { name: "", max: 100 }), nameLocation: "middle" as const },
    yAxis: valueAxis(t, "Cumulative share of revenue", (v: number) => `${v}%`, { max: 100 }),
    series: [
      { type: "line", data: [[0, 0], ...points], symbol: "none", lineStyle: { width: 2.4 }, areaStyle: { opacity: 0.1 }, markLine: { symbol: "none", silent: true, label: { color: t.textMuted, fontFamily: FONT, fontSize: 11 }, lineStyle: { color: t.palette[1], type: "dashed" }, data: [{ name: "Top 10% of sellers", xAxis: 10 }] } },
      { type: "line", data: [[0, 0], [100, 100]], symbol: "none", lineStyle: { type: "dotted", color: t.neutral, width: 1.5 }, silent: true, tooltip: { show: false } },
    ],
  };
}

export function sellerTrendOption(points: { period: string; value: number | null }[], grain: string, t: Tokens) {
  return {
    ...baseOption(t),
    legend: undefined,
    grid: { left: 8, right: 12, top: 28, bottom: 8, containLabel: true },
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", valueFormatter: (v: unknown) => formatBRL(v as number, true) },
    xAxis: timeAxis(t, points.map((p) => formatPeriod(p.period, grain))),
    yAxis: valueAxis(t, "GMV (BRL)", formatBRLCompact),
    series: [{ type: "line", symbol: "circle", symbolSize: 4, data: points.map((p) => val(p.value)), lineStyle: { width: 2.2 }, areaStyle: { opacity: 0.12 } }],
  };
}

// ---------------------------------------------------------------------------------------------
// Reviews
export function sentimentTrendOption(s: SentimentTrendResponse, t: Tokens) {
  const labels = s.points.map((p) => formatPeriod(p.period, s.grain));
  return {
    ...baseOption(t),
    tooltip: { ...baseOption(t).tooltip, trigger: "axis" },
    xAxis: timeAxis(t, labels),
    yAxis: [
      valueAxis(t, "Share of reviews", (v: number) => formatPercent(v, 0), { max: 1, min: 0 }),
      { ...valueAxis(t, "Average score (1 to 5)", (v: number) => String(v), { min: 1, max: 5 }), position: "right", splitLine: { show: false } },
    ],
    series: [
      { name: "Positive share", type: "line", symbol: "circle", symbolSize: 4, data: s.points.map((p) => val(p.positive_share)), itemStyle: { color: t.positive }, lineStyle: { width: 2.2 }, tooltip: { valueFormatter: (v: unknown) => formatPercent(v as number) } },
      { name: "Negative share", type: "line", symbol: "triangle", symbolSize: 6, data: s.points.map((p) => val(p.negative_share)), itemStyle: { color: t.negative }, lineStyle: { width: 2.2, type: "dashed" }, tooltip: { valueFormatter: (v: unknown) => formatPercent(v as number) } },
      { name: "Average score", type: "line", yAxisIndex: 1, symbol: "diamond", symbolSize: 5, data: s.points.map((p) => val(p.avg_score)), itemStyle: { color: t.palette[0] }, lineStyle: { width: 1.8, type: "dotted" }, tooltip: { valueFormatter: (v: unknown) => formatDecimal(v as number, 2) } },
    ],
  };
}

export function topicBarOption(tp: TopicsResponse, t: Tokens) {
  const rows = tp.topics.slice(0, 12);
  const name = (r: TopicsResponse["topics"][number]) => r.label ?? r.keywords.slice(0, 2).join(", ") ?? `Topic ${r.topic_id}`;
  return {
    ...baseOption(t),
    legend: undefined,
    grid: { left: 8, right: 72, top: 8, bottom: 8, containLabel: true },
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", axisPointer: { type: "shadow" }, formatter: (p: { dataIndex: number }[]) => { const r = rows[p[0]!.dataIndex]!; return `${strong(esc(name(r)))}<br/>${formatNumber(r.reviews)} reviews (${formatPercent(r.share)})<br/>Average score ${formatDecimal(r.avg_score, 2)}<br/>${formatPercent(r.negative_share, 0)} negative<br/>${esc(r.keywords.slice(0, 5).join(", "))}<br/><em>Click to see example reviews</em>`; } },
    xAxis: valueAxis(t, "Reviews (count)", formatCompactNumber, { name: "" }),
    yAxis: categoryAxis(t, rows.map(name), undefined, { inverse: true, axisLabel: axisLabel(t, { width: 140, overflow: "truncate" }) }),
    series: [{ type: "bar", data: rows.map((r) => ({ value: r.reviews, itemStyle: { color: (r.negative_share ?? 0) >= 0.5 ? t.negative : t.palette[0] } })), barMaxWidth: 20, label: { show: true, position: "right", color: t.textMuted, fontFamily: FONT, fontSize: 11, formatter: ({ dataIndex }: { dataIndex: number }) => formatCompactNumber(rows[dataIndex]!.reviews) } }],
  };
}

export function scoreDistributionOption(counts: number[], t: Tokens) {
  const total = counts.reduce((a, b) => a + b, 0);
  return {
    ...baseOption(t),
    legend: undefined,
    tooltip: { ...baseOption(t).tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: unknown) => `${formatNumber(v as number)} reviews` },
    xAxis: categoryAxis(t, ["1", "2", "3", "4", "5"], "Review score (stars)"),
    yAxis: valueAxis(t, "Reviews (count)", formatCompactNumber),
    series: [{ type: "bar", data: counts, barMaxWidth: 44, itemStyle: { borderRadius: [3, 3, 0, 0] }, label: { show: true, position: "top", color: t.textMuted, fontFamily: FONT, fontSize: 11, formatter: ({ value }: { value: number }) => (total ? formatPercent(value / total, 0) : "") } }],
  };
}

export { shortId };
export type { Pt };
