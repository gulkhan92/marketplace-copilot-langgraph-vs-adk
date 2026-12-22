import { describe, expect, it } from "vitest";
import { addDays, chartGrain, countActive, DEFAULT_FILTERS, filtersFromSaved, filtersToSaved, parseFilters, resolveRange, serializeFilters, toApiParams, withQuery, type Filters } from "./filters";
import { directionOf, formatBRL, formatBRLCompact, formatDateTime, formatDelta, formatMetric, formatPercent, formatPeriod, formatRange, prettyCategory, shortId } from "./format";
import { peakAnnotation, BRAZIL_TILES, categoryBarOption, tileMapOption, revenueTrendOption, histogramOption } from "./charts/options";
import { tokensFor } from "./charts/theme";
import { fileName, safeCell, svgMarkup, toCsv } from "./export";
import type { BreakdownResponse, TimeseriesResponse } from "./types";

const DATA = { bounds: { date_from: "2016-09-04", date_to: "2018-10-17" }, dense: { date_from: "2017-01-05", date_to: "2018-08-08" } };

describe("number formatting", () => {
  it("formats BRL with Intl, compactly for axes", () => {
    expect(formatBRL(1234.5)).toBe("R$1,234.50");
    expect(formatBRL(1234.5, true)).toBe("R$1,235");
    expect(formatBRLCompact(29_100_000)).toBe("R$29.1M");
    expect(formatBRL(null)).toBe("\u2014");
    expect(formatBRL(Number.NaN)).toBe("\u2014");
  });
  it("formats by the metric format the API reports", () => {
    expect(formatMetric(0.517, "percent")).toBe("51.7%");
    expect(formatMetric(3.004, "decimal_2")).toBe("3.00");
    expect(formatMetric(88543, "integer")).toBe("88,543");
    expect(formatMetric(88543, "integer", true)).toBe("88.5K");
    expect(formatMetric(17.46, "decimal_1")).toBe("17.5");
    expect(formatPercent(0.0345, 2)).toBe("3.45%");
  });
  it("shows rate changes in percentage points and amounts in percent", () => {
    expect(formatDelta(0.012, null, "percent")).toBe("+1.2 pp");
    expect(formatDelta(-0.05, null, "percent")).toBe("−5.0 pp");
    expect(formatDelta(500, 0.1234, "currency_brl")).toBe("+12.3%");
    expect(formatDelta(68364, null, "integer")).toBe("+68.4K");
    expect(formatDelta(null, null, "integer")).toBe("\u2014");
    expect(directionOf(0)).toBe("flat");
    expect(directionOf(2)).toBe("up");
    expect(directionOf(-2)).toBe("down");
  });
  it("formats calendar dates without a day shift and by grain", () => {
    expect(formatPeriod("2017-11-01", "month")).toBe("Nov 2017");
    expect(formatPeriod("2017-11-24", "day")).toBe("Nov 24, 2017");
    expect(formatPeriod("2017-10-01", "quarter")).toBe("Q4 2017");
    expect(formatRange("2018-01-01", "2018-03-31")).toBe("Jan 1, 2018 – Mar 31, 2018");
    expect(formatDateTime("2018-03-01")).toMatch(/Mar 1, 2018/);
    expect(formatDateTime(null)).toBe("\u2014");
    expect(prettyCategory("health_beauty")).toBe("Health beauty");
    expect(shortId("4a3ca9315b744ce9f8e9374361493884")).toBe("4a3ca931…3884");
  });
});

describe("filters in the URL", () => {
  it("round-trips every filter and leaves defaults out", () => {
    const f: Filters = { preset: "quarter", state: ["SP", "RJ"], category: ["health_beauty"], seller: ["abc"], compare: "previous_year" };
    const qs = serializeFilters(f).toString();
    expect(parseFilters(new URLSearchParams(qs))).toEqual({ ...f, from: undefined, to: undefined });
    expect(serializeFilters(DEFAULT_FILTERS).toString()).toBe("");
  });
  it("keeps unrelated parameters and a custom range", () => {
    const f: Filters = { ...DEFAULT_FILTERS, preset: "custom", from: "2017-02-01", to: "2017-03-01" };
    const qs = serializeFilters(f, new URLSearchParams("q=entrega&preset=year"));
    expect(qs.get("q")).toBe("entrega");
    expect(qs.get("preset")).toBe("custom");
    expect(parseFilters(qs)).toMatchObject({ preset: "custom", from: "2017-02-01", to: "2017-03-01" });
  });
  it("falls back to defaults for malformed values", () => {
    const f = parseFilters(new URLSearchParams("preset=nope&from=2017-13-45&to=x&state=SP,BRA,1,rj&compare=weird"));
    expect(f).toMatchObject({ preset: "full", compare: "none", state: ["SP", "RJ"] });
    expect(parseFilters(new URLSearchParams("preset=custom&from=2018-02-01&to=2018-01-01")).preset).toBe("full");
    expect(parseFilters(new URLSearchParams(`state=${"SP,".repeat(80)}RJ`)).state.length).toBeLessThanOrEqual(2);
  });
  it("counts the active filters", () => {
    expect(countActive(DEFAULT_FILTERS)).toBe(0);
    expect(countActive({ ...DEFAULT_FILTERS, state: ["SP"], compare: "previous_period", preset: "year" })).toBe(3);
  });
  it("round-trips a saved view through the same validation", () => {
    const f: Filters = { preset: "custom", from: "2017-05-01", to: "2017-06-30", state: ["SP"], category: [], seller: [], compare: "none" };
    expect(filtersToSaved(f)).toEqual({ preset: "custom", from: "2017-05-01", to: "2017-06-30", state: ["SP"] });
    expect(filtersFromSaved(filtersToSaved(f))).toEqual(f);
    expect(filtersFromSaved({ preset: "evil", state: ["<x>"] })).toEqual(DEFAULT_FILTERS);
  });
});

describe("date presets are relative to the data", () => {
  it("resolves each preset from the end of the dense window", () => {
    const at = (preset: Filters["preset"]) => resolveRange({ ...DEFAULT_FILTERS, preset }, DATA);
    expect(at("full")).toEqual(DATA.dense);
    expect(at("last30")).toEqual({ date_from: "2018-07-10", date_to: "2018-08-08" });
    expect(at("quarter")).toEqual({ date_from: "2018-06-01", date_to: "2018-08-08" });
    expect(at("year")).toEqual({ date_from: "2017-08-09", date_to: "2018-08-08" });
  });
  it("clamps a custom range into the data and never goes before the window", () => {
    expect(resolveRange({ ...DEFAULT_FILTERS, preset: "custom", from: "2010-01-01", to: "2030-01-01" }, DATA)).toEqual(DATA.bounds);
    expect(resolveRange({ ...DEFAULT_FILTERS, preset: "year" }, { bounds: DATA.bounds, dense: { date_from: "2018-01-01", date_to: "2018-03-01" } })?.date_from).toBe("2018-01-01");
  });
  it("is unknown until the bounds load, and falls back to the bounds without a dense window", () => {
    expect(resolveRange(DEFAULT_FILTERS, { bounds: null, dense: null })).toBeNull();
    expect(resolveRange(DEFAULT_FILTERS, { bounds: DATA.bounds, dense: null })).toEqual(DATA.bounds);
  });
  it("chooses a grain by range length and builds API parameters", () => {
    expect(chartGrain({ date_from: "2018-01-01", date_to: "2018-02-01" })).toBe("day");
    expect(chartGrain({ date_from: "2018-01-01", date_to: "2018-06-01" })).toBe("week");
    expect(chartGrain(DATA.dense)).toBe("month");
    expect(addDays("2018-03-01", -1)).toBe("2018-02-28");
    const params = toApiParams({ ...DEFAULT_FILTERS, state: ["SP"], seller: ["s1"], compare: "previous_year" }, DATA.dense, { compare: true });
    expect(params).toEqual({ date_from: "2017-01-05", date_to: "2018-08-08", state: ["SP"], seller_id: ["s1"], compare: "previous_year" });
    expect(toApiParams({ ...DEFAULT_FILTERS, compare: "previous_year" }, null)).toEqual({});
    expect(withQuery("/x", { b: ["1", "2"], a: "z", skip: undefined, n: 3 })).toBe("/x?a=z&b=1&b=2&n=3");
  });
});

describe("chart options", () => {
  const t = tokensFor("dark");
  const series = (points: [string, number | null][]): TimeseriesResponse => ({
    metric: { name: "gmv", label: "GMV", format: "currency_brl", description: "", tooltip: "", assumption: false },
    grain: "month",
    period: { date_from: "2017-01-01", date_to: "2017-12-31" },
    compare: "none",
    moving_average_window: 3,
    total: 10,
    comparison_total: null,
    points: points.map(([period, value]) => ({ period, value, moving_average: value, comparison: null })),
  });
  it("labels the peak as Black Friday only when the data peaks there", () => {
    const bf = series([["2017-10-01", 5], ["2017-11-01", 9], ["2017-12-01", 4]]);
    expect(peakAnnotation(bf.points, "month")?.label).toContain("Black Friday 2017");
    const other = series([["2017-05-01", 9], ["2017-11-01", 5]]);
    expect(peakAnnotation(other.points, "month")?.label).toBe("Peak: May 2017");
    expect(peakAnnotation(series([["2017-01-01", null]]).points, "month")).toBeNull();
    expect(peakAnnotation(series([["2017-11-24", 9], ["2017-11-25", 3]]).points, "day")?.label).toContain("Black Friday");
  });
  it("builds a trend with units in the axis title and the optional lines", () => {
    const option = revenueTrendOption(series([["2017-01-01", 1], ["2017-02-01", 2]]), t, { average: true, compare: true }) as { yAxis: { name: string }; series: unknown[] };
    expect(option.yAxis.name).toBe("GMV (BRL)");
    expect(option.series).toHaveLength(2);
    expect((revenueTrendOption(series([["2017-01-01", 1]]), t, { average: false, compare: false }) as { series: unknown[] }).series).toHaveLength(1);
  });
  it("leaves the grouped remainder out of the category bars", () => {
    const rows = ["a", "b", "other"].map((key, i) => ({ key, label: key, value: 10 - i, share: 0.3, orders: 1, extra: {} }));
    const b = { metric: series([]).metric, dimension: "category", period: series([]).period, total: 1, rows } as BreakdownResponse;
    const option = categoryBarOption(b, t) as { yAxis: { data: string[] } };
    expect(option.yAxis.data).toEqual(["A", "B"]);
  });
  it("places every state once on the tile map and colors the value dimension", () => {
    const positions = Object.values(BRAZIL_TILES).map(([x, y]) => `${x},${y}`);
    expect(Object.keys(BRAZIL_TILES)).toHaveLength(27);
    expect(new Set(positions).size).toBe(27);
    const rows = [{ key: "SP", label: "Sao Paulo", value: 5, share: null, orders: 2, extra: {} }];
    const option = tileMapOption({ metric: series([]).metric, dimension: "state", period: series([]).period, total: null, rows }, t, { unit: "x", format: String }) as { visualMap: { dimension: number; max: number }; series: { data: unknown[][] }[] };
    expect(option.visualMap.dimension).toBe(2);
    expect(option.visualMap.max).toBe(5);
    expect(option.series[0]!.data).toHaveLength(27);
  });
  it("sets decals only where color would be the only cue", () => {
    const hist = histogramOption([{ lower: 0, upper: 2, orders: 3 }], t, { xName: "Days" }) as { aria: { decal: { show: boolean } } };
    expect(hist.aria.decal.show).toBe(false);
  });
  it("keeps categorical colors distinct and legible in both themes", () => {
    for (const mode of ["light", "dark"] as const) {
      const tk = tokensFor(mode);
      expect(new Set(tk.palette).size).toBe(tk.palette.length);
      expect(tk.scale.length).toBeGreaterThanOrEqual(5);
    }
  });
});

describe("exports", () => {
  it("writes CSV with quoting and neutralizes spreadsheet formulas", () => {
    expect(safeCell("=SUM(A1)")).toBe("'=SUM(A1)");
    expect(safeCell("-1+1")).toBe("'-1+1");
    expect(safeCell(-5)).toBe("-5");
    expect(safeCell(null)).toBe("");
    expect(toCsv(["a", "b"], [{ a: "x,y", b: 'say "hi"' }, { a: "=cmd", b: 2 }])).toBe('a,b\n"x,y","say ""hi"""\n\'=cmd,2\n');
  });
  it("names files from the title and the date", () => {
    expect(fileName("Revenue over time!", "png", new Date("2018-03-05T10:00:00Z"))).toBe("revenue-over-time-2018-03-05.png");
    expect(fileName("???", "csv", new Date("2018-03-05T10:00:00Z"))).toBe("chart-2018-03-05.csv");
  });
  it("serializes an SVG with its size and a solid background", () => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("width", "300");
    svg.setAttribute("height", "120");
    const { markup, width, height } = svgMarkup(svg, "#0f1b30");
    expect([width, height]).toEqual([300, 120]);
    expect(markup).toContain('fill="#0f1b30"');
    expect(markup).toContain("xmlns");
  });
});
