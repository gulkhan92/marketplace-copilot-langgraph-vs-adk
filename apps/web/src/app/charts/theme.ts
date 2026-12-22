/**
 * The single chart theme: palette, font, grid, tooltip and axis formatting for light and dark.
 * Option builders take colors from here and never hardcode them.
 *
 * Categorical colors keep a contrast ratio of at least 3:1 against the card background (WCAG
 * 1.4.11) and stay distinguishable for the common forms of color blindness. Charts that show
 * several series also turn on decal patterns, so color is never the only cue.
 */
export type Mode = "light" | "dark";

export type Tokens = {
  mode: Mode;
  palette: string[];
  text: string;
  textMuted: string;
  axis: string;
  grid: string;
  surface: string;
  tooltipBg: string;
  /** Semantic colors for direction and bands. */
  positive: string;
  negative: string;
  neutral: string;
  band: string;
  /** Sequential scale for heatmaps and maps, light to dark intensity. */
  scale: string[];
  /** Diverging use of one hue: weak to strong. */
  accent: string;
};

const LIGHT: Tokens = {
  mode: "light",
  palette: ["#1F5FBF", "#C2570C", "#0B7285", "#8A3FA8", "#4D7C0F", "#B3365F", "#5B6677", "#9A6700"],
  text: "#141A23",
  textMuted: "#4B586A",
  axis: "#C3CCD6",
  grid: "#E4E9EF",
  surface: "#FFFFFF",
  tooltipBg: "#FFFFFF",
  positive: "#137A3F",
  negative: "#B42318",
  neutral: "#5B6677",
  band: "rgba(31, 95, 191, 0.14)",
  scale: ["#E6F4F7", "#B6DDE6", "#76BDCC", "#2F93A8", "#0B7285", "#074B58"],
  accent: "#0B7285",
};

const DARK: Tokens = {
  mode: "dark",
  palette: ["#6EA8FE", "#F4A261", "#4FD1C5", "#C79BEA", "#A3D65C", "#F28DB2", "#A9B4C2", "#E6B450"],
  text: "#E8EDF3",
  textMuted: "#AAB6C5",
  axis: "#3A4C69",
  grid: "#1C2D47",
  surface: "#0F1B30",
  tooltipBg: "#16253F",
  positive: "#4CC07F",
  negative: "#F2877D",
  neutral: "#8A98AA",
  band: "rgba(110, 168, 254, 0.2)",
  scale: ["#12263F", "#17435A", "#1B6678", "#2A93A5", "#5FC4D4", "#B5EBF2"],
  accent: "#38B2C4",
};

export const tokensFor = (mode: Mode): Tokens => (mode === "dark" ? DARK : LIGHT);

export const FONT = "Inter Variable, ui-sans-serif, system-ui, sans-serif";

/** The base option every chart starts from. */
export function baseOption(t: Tokens) {
  return {
    color: t.palette,
    backgroundColor: "transparent",
    textStyle: { fontFamily: FONT, color: t.text },
    // The wrapper around the chart carries the accessible name; the library's generated label is off so the two never clash.
    aria: { enabled: true, label: { enabled: false }, decal: { show: true } },
    animation: !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches,
    animationDuration: 400,
    grid: { left: 8, right: 16, top: 36, bottom: 8, containLabel: true },
    legend: { top: 0, type: "scroll", icon: "roundRect", itemWidth: 14, itemHeight: 8, textStyle: { color: t.textMuted, fontFamily: FONT, fontSize: 12 }, pageIconColor: t.text, pageTextStyle: { color: t.textMuted } },
    tooltip: {
      confine: true,
      backgroundColor: t.tooltipBg,
      borderColor: t.axis,
      borderWidth: 1,
      padding: [8, 10],
      textStyle: { color: t.text, fontFamily: FONT, fontSize: 12 },
      extraCssText: "box-shadow: 0 4px 12px rgb(0 0 0 / 0.2); font-variant-numeric: tabular-nums;",
    },
  };
}

export const axisLabel = (t: Tokens, extra: object = {}) => ({ color: t.textMuted, fontFamily: FONT, fontSize: 11, ...extra });

/** A value axis with a title carrying the unit, as the chart standard requires. */
export function valueAxis(t: Tokens, name: string, formatter?: (v: number) => string, extra: object = {}) {
  return {
    type: "value" as const,
    name,
    nameLocation: "end" as const,
    nameGap: 12,
    nameTextStyle: { color: t.textMuted, fontFamily: FONT, fontSize: 11, align: "left" as const },
    axisLabel: axisLabel(t, formatter ? { formatter } : {}),
    axisLine: { show: false },
    axisTick: { show: false },
    splitLine: { lineStyle: { color: t.grid } },
    ...extra,
  };
}

export function categoryAxis(t: Tokens, data: (string | number)[], name?: string, extra: object = {}) {
  return {
    type: "category" as const,
    data,
    name,
    nameLocation: "middle" as const,
    nameGap: 28,
    nameTextStyle: { color: t.textMuted, fontFamily: FONT, fontSize: 11 },
    axisLabel: axisLabel(t),
    axisLine: { lineStyle: { color: t.axis } },
    axisTick: { show: false },
    ...extra,
  };
}

export function timeAxis(t: Tokens, labels: string[], extra: object = {}) {
  return categoryAxis(t, labels, undefined, { boundaryGap: false, axisLabel: axisLabel(t, { hideOverlap: true }), ...extra });
}

/** Reads the active mode from the document, for code outside the React tree (tests, exports). */
export const currentMode = (): Mode => (document.documentElement.classList.contains("dark") ? "dark" : "light");

/** The base option with pattern fills switched on or off (see the chart standard in docs/FRONTEND.md). */
export const baseOptionWith = (t: Tokens, decal = false) => ({ ...baseOption(t), aria: { enabled: true, label: { enabled: false }, decal: { show: decal } } });
