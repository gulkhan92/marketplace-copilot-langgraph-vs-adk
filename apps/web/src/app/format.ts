/** Number and date formatting for the dashboards. One place, so every chart and table agrees. */

export type MetricFormat = "currency_brl" | "integer" | "percent" | "decimal_1" | "decimal_2" | string;

/** The dataset stores local Brazil time without a zone; timestamps are shown in this zone. */
export const TIME_ZONE = "America/Sao_Paulo";

const brl = new Intl.NumberFormat("en-US", { style: "currency", currency: "BRL", maximumFractionDigits: 2 });
const brlWhole = new Intl.NumberFormat("en-US", { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
const brlCompact = new Intl.NumberFormat("en-US", { style: "currency", currency: "BRL", notation: "compact", maximumFractionDigits: 1 });
const integer = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const dec1 = new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const dec2 = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const pct1 = new Intl.NumberFormat("en-US", { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
const pct0 = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 0 });

const DASH = "\u2014";
const finite = (v: number | null | undefined): v is number => typeof v === "number" && Number.isFinite(v);

export const formatBRL = (v: number | null | undefined, whole = false) => (finite(v) ? (whole ? brlWhole : brl).format(v) : DASH);
export const formatBRLCompact = (v: number | null | undefined) => (finite(v) ? brlCompact.format(v) : DASH);
export const formatNumber = (v: number | null | undefined) => (finite(v) ? integer.format(v) : DASH);
export const formatCompactNumber = (v: number | null | undefined) => (finite(v) ? compact.format(v) : DASH);
export const formatDecimal = (v: number | null | undefined, digits: 1 | 2 = 1) => (finite(v) ? (digits === 1 ? dec1 : dec2).format(v) : DASH);
const pct2 = new Intl.NumberFormat("en-US", { style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const formatPercent = (v: number | null | undefined, digits: 0 | 1 | 2 = 1) => (finite(v) ? (digits === 0 ? pct0 : digits === 2 ? pct2 : pct1).format(v) : DASH);

/** Formats a metric value by the `format` the API reports for it. */
export function formatMetric(value: number | null | undefined, format: MetricFormat, compactForm = false): string {
  switch (format) {
    case "currency_brl":
      return compactForm ? formatBRLCompact(value) : formatBRL(value, true);
    case "integer":
      return compactForm ? formatCompactNumber(value) : formatNumber(value);
    case "percent":
      return formatPercent(value);
    case "decimal_2":
      return formatDecimal(value, 2);
    default:
      return formatDecimal(value, 1);
  }
}

/** A change between two values as text: percent for amounts, percentage points for rates. */
export function formatDelta(delta: number | null | undefined, deltaPct: number | null | undefined, format: MetricFormat): string {
  if (!finite(delta)) return DASH;
  const sign = delta > 0 ? "+" : delta < 0 ? "−" : "";
  if (format === "percent") return `${sign}${Math.abs(delta * 100).toFixed(1)} pp`;
  if (finite(deltaPct)) return `${sign}${Math.abs(deltaPct * 100).toFixed(1)}%`;
  // No percentage when the earlier value was zero: show the absolute change in the metric's own unit.
  return `${sign}${formatMetric(Math.abs(delta), format, true)}`;
}

export type Direction = "up" | "down" | "flat";
export const directionOf = (delta: number | null | undefined, tolerance = 1e-9): Direction =>
  !finite(delta) || Math.abs(delta) <= tolerance ? "flat" : delta > 0 ? "up" : "down";

// Calendar dates ("2018-03-01") carry no time zone, so they are formatted in UTC to avoid a day shift.
const parts = (iso: string) => iso.split("-").map(Number) as [number, number, number];
const utc = (iso: string) => {
  const [y, m, d] = parts(iso);
  return new Date(Date.UTC(y, (m || 1) - 1, d || 1));
};
export const formatDay = (iso: string) => utc(iso).toLocaleDateString("en-US", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
export const formatMonth = (iso: string) => utc(iso).toLocaleDateString("en-US", { month: "short", year: "numeric", timeZone: "UTC" });
export const formatShortDay = (iso: string) => utc(iso).toLocaleDateString("en-US", { day: "numeric", month: "short", timeZone: "UTC" });

export function formatRange(from: string, to: string): string {
  return `${formatDay(from)} – ${formatDay(to)}`;
}

/** Label of a period start on a time axis, by grain. */
export function formatPeriod(iso: string, grain: string): string {
  if (grain === "month") return formatMonth(iso);
  if (grain === "year") return iso.slice(0, 4);
  if (grain === "quarter") return `Q${Math.floor((Number(iso.slice(5, 7)) - 1) / 3) + 1} ${iso.slice(0, 4)}`;
  return formatDay(iso);
}

/** A timestamp from the API (local Brazil time, no zone) as a readable date and time. */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const date = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(date.getTime())) return DASH;
  return new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeStyle: iso.length <= 10 ? undefined : "short" }).format(date);
}

/** A readable label for a category such as "health_beauty". */
export const prettyCategory = (name: string) => name.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

/** An abbreviated seller id for tables ("4a3ca931...e9374"), with the full id kept in a title. */
export const shortId = (id: string) => (id.length > 14 ? `${id.slice(0, 8)}…${id.slice(-4)}` : id);
