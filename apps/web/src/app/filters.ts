/**
 * The global filters of the application. They live in the URL, so a view can be shared and
 * the back button works. Presets are relative to the dataset (the data is historical), not to today.
 */

export type Preset = "last30" | "quarter" | "year" | "full" | "custom";
export type Compare = "none" | "previous_period" | "previous_year";

export type Filters = {
  preset: Preset;
  /** Used when preset is "custom". */
  from?: string;
  to?: string;
  state: string[];
  category: string[];
  seller: string[];
  compare: Compare;
};

export type Range = { date_from: string; date_to: string };
export type DataBounds = { bounds: Range | null; dense: Range | null };

export const DEFAULT_FILTERS: Filters = { preset: "full", state: [], category: [], seller: [], compare: "none" };

export const PRESETS: { value: Exclude<Preset, "custom">; label: string; hint: string }[] = [
  { value: "last30", label: "Last 30 days", hint: "The 30 days up to the end of the dataset's busy period" },
  { value: "quarter", label: "Last quarter", hint: "The last three calendar months of the busy period" },
  { value: "year", label: "Last 12 months", hint: "The year up to the end of the busy period" },
  { value: "full", label: "Full range", hint: "The whole busy period of the dataset" },
];

const ISO = /^\d{4}-\d{2}-\d{2}$/;
const PRESET_VALUES = new Set<string>(["last30", "quarter", "year", "full", "custom"]);
const COMPARE_VALUES = new Set<string>(["none", "previous_period", "previous_year"]);
const MAX_LIST = 50;

const list = (value: string | null): string[] =>
  value
    ? [...new Set(value.split(",").map((v) => v.trim()).filter(Boolean))].slice(0, MAX_LIST)
    : [];

const validDate = (value: string | null): string | undefined => {
  if (!value || !ISO.test(value)) return undefined;
  const d = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(d.getTime()) || d.toISOString().slice(0, 10) !== value ? undefined : value;
};

/** Reads filters from a query string. Unknown or malformed values fall back to the defaults. */
export function parseFilters(params: URLSearchParams): Filters {
  const preset = params.get("preset");
  const compare = params.get("compare");
  const from = validDate(params.get("from"));
  const to = validDate(params.get("to"));
  const custom = !!from && !!to && from <= to;
  let resolved: Preset = "full";
  if (custom && (preset === "custom" || !preset)) resolved = "custom";
  else if (preset && preset !== "custom" && PRESET_VALUES.has(preset)) resolved = preset as Preset;
  return {
    preset: resolved,
    from: resolved === "custom" ? from : undefined,
    to: resolved === "custom" ? to : undefined,
    state: list(params.get("state")).map((s) => s.toUpperCase()).filter((s) => /^[A-Z]{2}$/.test(s)),
    category: list(params.get("category")),
    seller: list(params.get("seller")),
    compare: compare && COMPARE_VALUES.has(compare) ? (compare as Compare) : "none",
  };
}

/** Writes filters to a query string. Defaults are left out, so the clean URL is the unfiltered view. */
export function serializeFilters(filters: Filters, extra?: URLSearchParams): URLSearchParams {
  const params = new URLSearchParams(extra);
  for (const key of ["preset", "from", "to", "state", "category", "seller", "compare"]) params.delete(key);
  if (filters.preset === "custom" && filters.from && filters.to) {
    params.set("preset", "custom");
    params.set("from", filters.from);
    params.set("to", filters.to);
  } else if (filters.preset !== "full") {
    params.set("preset", filters.preset);
  }
  if (filters.state.length) params.set("state", filters.state.join(","));
  if (filters.category.length) params.set("category", filters.category.join(","));
  if (filters.seller.length) params.set("seller", filters.seller.join(","));
  if (filters.compare !== "none") params.set("compare", filters.compare);
  return params;
}

const dayMs = 86_400_000;
const toDate = (iso: string) => new Date(`${iso}T00:00:00Z`);
const toIso = (d: Date) => d.toISOString().slice(0, 10);
export const addDays = (iso: string, days: number) => toIso(new Date(toDate(iso).getTime() + days * dayMs));
const clamp = (value: string, min: string, max: string) => (value < min ? min : value > max ? max : value);

/** The first day of the month `months` before the month of `iso`. */
function monthStart(iso: string, monthsBack: number): string {
  const d = toDate(iso);
  return toIso(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() - monthsBack, 1)));
}

/**
 * Turns the filters into dates. "Last" means relative to the end of the dataset's busy period
 * (its default range): the first and last weeks of the public dataset hold only a few orders, so
 * a window ending there would show an empty chart. Returns null while the bounds are unknown.
 */
export function resolveRange(filters: Filters, data: DataBounds): Range | null {
  const bounds = data.bounds;
  const dense = data.dense ?? bounds;
  if (!bounds || !dense) return null;
  const lo = bounds.date_from;
  const hi = bounds.date_to;
  switch (filters.preset) {
    case "custom":
      if (filters.from && filters.to) return { date_from: clamp(filters.from, lo, hi), date_to: clamp(filters.to, lo, hi) };
      return dense;
    case "last30":
      return { date_from: clamp(addDays(dense.date_to, -29), dense.date_from, dense.date_to), date_to: dense.date_to };
    case "quarter":
      return { date_from: clamp(monthStart(dense.date_to, 2), dense.date_from, dense.date_to), date_to: dense.date_to };
    case "year":
      return { date_from: clamp(addDays(dense.date_to, -364), dense.date_from, dense.date_to), date_to: dense.date_to };
    default:
      return dense;
  }
}

/** The query parameters the analytics endpoints take. */
export function toApiParams(filters: Filters, range: Range | null, options: { compare?: boolean } = {}): Record<string, string | string[]> {
  const params: Record<string, string | string[]> = {};
  if (range) {
    params.date_from = range.date_from;
    params.date_to = range.date_to;
  }
  if (filters.state.length) params.state = filters.state;
  if (filters.category.length) params.category = filters.category;
  if (filters.seller.length) params.seller_id = filters.seller;
  if (options.compare && filters.compare !== "none") params.compare = filters.compare;
  return params;
}

export type QueryValue = string | number | boolean | string[] | undefined | null;

/** Builds a path with a query string. Arrays repeat the key, as the API expects. */
export function withQuery(path: string, params: Record<string, QueryValue> = {}): string {
  const query = new URLSearchParams();
  for (const key of Object.keys(params).sort()) {
    const value = params[key];
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) for (const v of value) query.append(key, v);
    else query.append(key, String(value));
  }
  const text = query.toString();
  return text ? `${path}?${text}` : path;
}

export const countActive = (f: Filters) =>
  (f.preset !== "full" ? 1 : 0) + (f.state.length ? 1 : 0) + (f.category.length ? 1 : 0) + (f.seller.length ? 1 : 0) + (f.compare !== "none" ? 1 : 0);

export const isDefault = (f: Filters) => countActive(f) === 0;

/** Describes the comparison period for a label, e.g. "vs previous period". */
export const compareLabel = (compare: Compare) => (compare === "previous_year" ? "previous year" : compare === "previous_period" ? "previous period" : "");

export type SavedFilters = Record<string, string | string[]>;

/** The compact form stored in `app.saved_views.filters`. Default values are left out. */
export function filtersToSaved(f: Filters): SavedFilters {
  const saved: SavedFilters = {};
  if (f.preset !== "full") saved.preset = f.preset;
  if (f.preset === "custom" && f.from && f.to) {
    saved.from = f.from;
    saved.to = f.to;
  }
  if (f.state.length) saved.state = f.state;
  if (f.category.length) saved.category = f.category;
  if (f.seller.length) saved.seller = f.seller;
  if (f.compare !== "none") saved.compare = f.compare;
  return saved;
}

/** Reads a stored view back. It goes through the same validation as a URL, so a stale or edited value cannot break the page. */
export function filtersFromSaved(saved: SavedFilters): Filters {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(saved)) params.set(key, Array.isArray(value) ? value.join(",") : String(value));
  return parseFilters(params);
}

/** The grain for a trend chart over a range: days for a few weeks, weeks for a few months, otherwise months. */
export function chartGrain(range: Range | null): "day" | "week" | "month" {
  if (!range) return "month";
  const days = Math.round((toDate(range.date_to).getTime() - toDate(range.date_from).getTime()) / dayMs) + 1;
  return days <= 62 ? "day" : days <= 250 ? "week" : "month";
}
