import { useDashboard, useMetricQuery } from "../dashboard";
import { chartGrain } from "../filters";
import { formatBRL, formatBRLCompact, formatNumber, formatPercent } from "../format";
import { ChartCard } from "../components/ChartCard";
import { FilterBar } from "../components/FilterBar";
import { KpiCard, KpiSkeleton } from "../components/KpiCard";
import { PageHeader } from "../components/PageHeader";
import { categoryBarOption, funnelOption, revenueTrendOption, tileMapOption } from "../charts/options";
import type { BreakdownResponse, FunnelResponse, KpiResponse, TimeseriesResponse } from "../types";

export default function Overview() {
  const { range, filters } = useDashboard();
  const grain = chartGrain(range);
  const kpis = useMetricQuery<KpiResponse>("/api/v1/analytics/kpis");
  const trend = useMetricQuery<TimeseriesResponse>("/api/v1/analytics/revenue/timeseries", { metric: "gmv", grain }, { compare: true });
  const byState = useMetricQuery<BreakdownResponse>("/api/v1/analytics/revenue/by-state");
  const byCategory = useMetricQuery<BreakdownResponse>("/api/v1/analytics/revenue/by-category", { limit: 10 });
  const funnel = useMetricQuery<FunnelResponse>("/api/v1/analytics/orders/funnel");

  return (
    <>
      <PageHeader title="Overview" path="/app" description="The headline numbers for the selected period, how they changed, and where the revenue comes from." />
      <FilterBar page="overview" />
      <section aria-label="Key metrics" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-busy={kpis.isPending}>
        <h2 className="sr-only">Key metrics</h2>
        {kpis.isPending ? Array.from({ length: 8 }, (_, i) => <KpiSkeleton key={i} />) : null}
        {kpis.isError ? (
          <p role="alert" className="col-span-full rounded-lg border border-danger/40 bg-danger-soft p-3 text-danger">
            The key metrics could not be loaded. {kpis.error.message}{" "}
            <button type="button" className="font-semibold underline" onClick={() => kpis.refetch()}>Try again</button>
          </p>
        ) : null}
        {kpis.data?.kpis.map((k) => <KpiCard key={k.metric.name} kpi={k} grain={kpis.data.grain} />)}
      </section>
      <ChartCard
        title="Revenue trend"
        description={`GMV by ${grain}${filters.compare !== "none" ? `, with the ${filters.compare === "previous_year" ? "previous year" : "previous period"} for comparison` : ""}. The marker shows the peak.`}
        query={trend}
        isEmpty={(d) => d.points.every((p) => !p.value)}
        build={(d, t) => revenueTrendOption(d, t, { average: false, compare: true })}
        label={(d) => `Line chart of ${d.metric.label} by ${d.grain}, ${d.points.length} points, total ${formatBRL(d.total, true)}`}
        csv={(d) => ({ columns: ["period", "value", "comparison"], rows: d.points.map((p) => ({ period: p.period, value: p.value, comparison: p.comparison })) })}
        height={320}
      />
      <div className="grid gap-4 xl:grid-cols-2">
        <ChartCard
          title="GMV by customer state"
          description="Each tile is a state, placed roughly where it lies on the map; a darker tile means more GMV."
          query={byState}
          isEmpty={(d) => d.rows.length === 0}
          build={(d, t) => tileMapOption(d, t, { unit: "GMV", format: (v) => formatBRLCompact(v), tooltipExtra: (r) => `${formatNumber(r.orders)} orders` })}
          label={(d) => `Tile map of GMV for ${d.rows.length} Brazilian states; the largest is ${d.rows[0]?.label ?? d.rows[0]?.key}`}
          csv={(d) => ({ columns: ["state", "name", "gmv", "share", "orders"], rows: d.rows.map((r) => ({ state: r.key, name: r.label, gmv: r.value, share: r.share, orders: r.orders })) })}
          height={360}
        />
        <ChartCard
          title="Top categories by GMV"
          description="The ten product categories that bring in the most revenue."
          query={byCategory}
          isEmpty={(d) => d.rows.length === 0}
          build={categoryBarOption}
          label={(d) => `Bar chart of GMV for the top ${Math.min(10, d.rows.length)} categories; the largest is ${d.rows[0]?.key}`}
          csv={(d) => ({ columns: ["category", "gmv", "share", "orders"], rows: d.rows.map((r) => ({ category: r.key, gmv: r.value, share: r.share, orders: r.orders })) })}
          height={360}
        />
      </div>
      <ChartCard
        title="Order status funnel"
        description={(funnel.data ? `Cancellation rate ${formatPercent(funnel.data.cancellation_rate)}. ` : "") + "Stages come from the final status of each order."}
        query={funnel}
        isEmpty={(d) => d.total_orders === 0}
        build={funnelOption}
        label={(d) => `Bar chart of ${formatNumber(d.total_orders)} orders across ${d.stages.length} stages`}
        csv={(d) => ({ columns: ["stage", "orders", "share"], rows: d.stages.map((s) => ({ stage: s.stage, orders: s.orders, share: s.share })) })}
        height={260}
        footer={funnel.data?.note}
      />
    </>
  );
}
