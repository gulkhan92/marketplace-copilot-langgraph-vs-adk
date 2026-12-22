import { ChartCard } from "../components/ChartCard";
import { axisLabel, baseOption, categoryAxis, timeAxis, valueAxis, type Tokens } from "../charts/theme";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatMetric } from "../format";
import type { ChartSpec } from "./state";

const FORMAT: Record<string, string> = { currency_brl: "currency_brl", brl: "currency_brl", integer: "integer", percent: "percent", decimal_1: "decimal_1", decimal_2: "decimal_2" };
const unitFormat = (unit: string) => FORMAT[unit] ?? "decimal_1";

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : v !== null && v !== "" && !Number.isNaN(Number(v)) ? Number(v) : null);
const text = (v: unknown) => (v === null || v === undefined ? "" : String(v));

/** The ECharts option for a chart the copilot described. Pure, so it is tested without a DOM. */
export function chartSpecOption(spec: ChartSpec, t: Tokens) {
  const format = unitFormat(spec.unit);
  const labels = spec.points.map((p) => text(p[spec.x]));
  const values = spec.points.map((p) => num(p[spec.y]));
  const unitName = format === "currency_brl" ? "BRL" : format === "percent" ? "share" : format === "integer" ? "count" : "";
  const axisName = `${spec.y}${unitName ? ` (${unitName})` : ""}`;
  const base = baseOption(t);
  return {
    ...base,
    legend: undefined,
    tooltip: { ...base.tooltip, trigger: "axis", axisPointer: { type: spec.kind === "bar" ? "shadow" : "line" }, valueFormatter: (v: unknown) => formatMetric(num(v), format) },
    xAxis: spec.kind === "line" ? timeAxis(t, labels) : categoryAxis(t, labels, spec.x, { axisLabel: axisLabel(t, { hideOverlap: true }) }),
    yAxis: valueAxis(t, axisName, (v: number) => formatMetric(v, format, true)),
    series: [
      spec.kind === "line"
        ? { type: "line", symbol: "circle", symbolSize: 5, data: values, lineStyle: { width: 2.4 }, areaStyle: { opacity: 0.1 } }
        : { type: "bar", data: values, barMaxWidth: 36, itemStyle: { borderRadius: [3, 3, 0, 0] } },
    ],
  };
}

/** A chart (or a table) from a ChartSpec, with the same loading, download and theme behavior as the dashboards. */
export function ChartSpecView({ spec }: { spec: ChartSpec }) {
  const format = unitFormat(spec.unit);
  if (spec.kind === "table") {
    const columns = spec.points.length ? Object.keys(spec.points[0]!) : [spec.x, spec.y];
    return (
      <div role="group" aria-label={spec.title} className="my-3 rounded-xl border border-border bg-card p-3">
        <h4 className="mb-2 font-semibold">{spec.title}</h4>
        <Table aria-label={spec.title}>
          <TableHead>
            <tr>{columns.map((c) => <TableHeader key={c}>{c}</TableHeader>)}</tr>
          </TableHead>
          <TableBody>
            {spec.points.map((p, i) => (
              <TableRow key={i}>{columns.map((c) => <TableCell key={c}>{typeof p[c] === "number" ? formatMetric(p[c] as number, c === spec.y ? format : "integer") : text(p[c])}</TableCell>)}</TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    );
  }
  return (
    <ChartCard
      title={spec.title}
      headingLevel={3}
      query={{ data: spec, isPending: false, isError: false, error: null, refetch: () => undefined }}
      isEmpty={(d) => d.points.length === 0}
      build={chartSpecOption}
      label={(d) => `${d.kind === "line" ? "Line" : "Bar"} chart: ${d.title}, ${d.points.length} points`}
      csv={(d) => ({ columns: [d.x, d.y], rows: d.points.map((p) => ({ [d.x]: p[d.x], [d.y]: p[d.y] })) })}
      height={260}
      className="my-3"
      landmark={false}
    />
  );
}
