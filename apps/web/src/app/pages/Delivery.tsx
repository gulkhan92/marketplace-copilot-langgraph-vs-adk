import { Fragment } from "react";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useDashboard, useMetricQuery } from "../dashboard";
import { chartGrain } from "../filters";
import { formatDecimal, formatNumber, formatPercent } from "../format";
import { ChartCard } from "../components/ChartCard";
import { FilterBar } from "../components/FilterBar";
import { KpiCard, KpiSkeleton } from "../components/KpiCard";
import { PageHeader } from "../components/PageHeader";
import { histogramOption, onTimeTrendOption, reviewImpactOption, stateBoxOption, stateLeagueBars } from "../charts/options";
import type { BreakdownResponse, DeliveryDistribution, DeliveryInsights, DeliverySummary } from "../types";

export default function Delivery() {
  const { range } = useDashboard();
  const summary = useMetricQuery<DeliverySummary>("/api/v1/analytics/delivery/summary");
  const distribution = useMetricQuery<DeliveryDistribution>("/api/v1/analytics/delivery/distribution", { bin_days: 2 });
  const insights = useMetricQuery<DeliveryInsights>("/api/v1/analytics/delivery/insights");
  const byState = useMetricQuery<BreakdownResponse>("/api/v1/analytics/delivery/by-state");
  const onTime = summary.data?.metrics.find((m) => m.metric.name === "on_time_rate");
  void range;
  const grain = chartGrain(range);
  return (
    <>
      <PageHeader title="Delivery" path="/app/delivery" description="Whether orders arrive when promised, how long they take, and what late delivery costs in customer satisfaction." />
      <FilterBar page="delivery" />
      <section aria-label="Delivery metrics" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-busy={summary.isPending}>
        <h2 className="sr-only">Delivery metrics</h2>
        {summary.isPending ? Array.from({ length: 4 }, (_, i) => <KpiSkeleton key={i} />) : null}
        {summary.isError ? <p role="alert" className="col-span-full text-danger">The delivery metrics could not be loaded. {summary.error.message}</p> : null}
        {summary.data?.metrics.map((k) => <KpiCard key={k.metric.name} kpi={k} grain={grain} />)}
      </section>
      <ChartCard
        title="On-time rate over time"
        description="Share of delivered orders that arrived on or before the estimated date."
        query={{ ...summary, data: onTime?.sparkline.length ? onTime.sparkline : summary.data ? [] : undefined }}
        isEmpty={(d) => d.length === 0}
        build={(d, t) => onTimeTrendOption(d, grain, t)}
        label={(d) => `Line chart of the on-time rate, ${d.length} points`}
        csv={(d) => ({ columns: ["period", "on_time_rate"], rows: d.map((p) => ({ period: p.period, on_time_rate: p.value })) })}
        height={280}
      />
      <div className="grid gap-4 xl:grid-cols-2">
        <ChartCard
          title="Delivery time distribution"
          description="Days from purchase to delivery, in two-day bins. Dashed lines mark the median and the 90th percentile."
          query={distribution}
          isEmpty={(d) => d.orders === 0}
          build={(d, t) => histogramOption(d.bins, t, { xName: "Days from purchase to delivery", marks: [d.p50 !== null ? { name: `Median ${formatDecimal(d.p50)} d`, at: d.p50 } : null, d.p90 !== null ? { name: `P90 ${formatDecimal(d.p90)} d`, at: d.p90 } : null].filter((m): m is { name: string; at: number } => !!m) })}
          label={(d) => `Histogram of delivery time for ${formatNumber(d.orders)} orders, median ${formatDecimal(d.p50)} days`}
          csv={(d) => ({ columns: ["lower_days", "upper_days", "orders"], rows: d.bins.map((b) => ({ lower_days: b.lower, upper_days: b.upper, orders: b.orders })) })}
          height={320}
        />
        <ChartCard
          title="Estimated versus actual delivery"
          description={insights.data ? `On the median order the parcel arrived ${Math.abs(insights.data.median_gap_days ?? 0)} days ${(insights.data.median_gap_days ?? 0) <= 0 ? "before" : "after"} the estimate.` : "Days between the delivery date and the estimated date; negative means early."}
          query={insights}
          isEmpty={(d) => d.orders === 0}
          build={(d, t) => histogramOption(d.gap_bins.map((b) => ({ lower: b.lower, upper: b.upper === null ? null : b.upper + 1, orders: b.orders })), t, { xName: "Delivery date minus estimated date (days, negative is early)", colorBy: (lower) => (lower > 0 ? t.negative : undefined) })}
          label={(d) => `Histogram of the gap between actual and estimated delivery for ${formatNumber(d.orders)} orders`}
          csv={(d) => ({ columns: ["lower_days", "upper_days", "orders"], rows: d.gap_bins.map((b) => ({ lower_days: b.lower, upper_days: b.upper, orders: b.orders })) })}
          height={320}
          footer={insights.data?.note}
        />
        <ChartCard
          title="Late delivery lowers review scores"
          description="Average review score of orders, grouped by how early or late they arrived."
          query={insights}
          isEmpty={(d) => d.review_impact.every((b) => b.reviewed_orders === 0)}
          build={(d, t) => reviewImpactOption(d.review_impact, t)}
          label={(d) => `Bar chart of the average review score by delivery gap, from ${formatDecimal(d.review_impact.find((b) => b.reviewed_orders)?.avg_review_score ?? null, 2)}`}
          csv={(d) => ({ columns: ["bucket", "orders", "reviewed_orders", "avg_review_score", "low_score_share"], rows: d.review_impact.map((b) => ({ bucket: b.label, orders: b.orders, reviewed_orders: b.reviewed_orders, avg_review_score: b.avg_review_score, low_score_share: b.low_score_share })) })}
          height={320}
        />
        <ChartCard
          title="Delivery time by state"
          description="Median, middle half and 5th to 95th percentile range of delivery days, for states with at least 20 orders."
          query={insights}
          isEmpty={(d) => d.state_spread.length === 0}
          emptyText="No state has enough orders under these filters."
          build={(d, t) => stateBoxOption(d.state_spread, t)}
          label={(d) => `Box plot of delivery days for ${d.state_spread.length} states`}
          csv={(d) => ({ columns: ["state", "orders", "p05", "q1", "median", "q3", "p95"], rows: d.state_spread.map((r) => ({ ...r })) })}
          height={320}
        />
      </div>
      <ChartCard
        title="State league table"
        description="On-time rate by customer state, lowest first."
        query={byState}
        isEmpty={(d) => d.rows.length === 0}
        build={(d, t) => stateLeagueBars(d.rows, t)}
        label={(d) => `Bar chart of the on-time rate for the ${Math.min(15, d.rows.length)} states with the lowest rate`}
        csv={(d) => ({ columns: ["state", "name", "on_time_rate", "delivery_days", "orders"], rows: d.rows.map((r) => ({ state: r.key, name: r.label, on_time_rate: r.value, delivery_days: r.extra.delivery_days, orders: r.orders })) })}
        height={400}
      />
      {byState.data ? (
        <Table aria-label="League table of states">
          <caption className="sr-only">Delivery performance by state</caption>
          <TableHead>
            <tr>
              <TableHeader>State</TableHeader>
              <TableHeader className="text-right">On-time rate</TableHeader>
              <TableHeader className="text-right">Mean days</TableHeader>
              <TableHeader className="text-right">Orders</TableHeader>
            </tr>
          </TableHead>
          <TableBody>
            {[...byState.data.rows].sort((a, b) => (a.value ?? 1) - (b.value ?? 1)).map((r) => (
              <Fragment key={r.key}>
                <TableRow>
                  <TableCell className="font-semibold">{r.label ?? r.key} ({r.key})</TableCell>
                  <TableCell className="text-right">{formatPercent(r.value)}</TableCell>
                  <TableCell className="text-right">{formatDecimal(r.extra.delivery_days ?? null)}</TableCell>
                  <TableCell className="text-right">{formatNumber(r.orders)}</TableCell>
                </TableRow>
              </Fragment>
            ))}
          </TableBody>
        </Table>
      ) : null}
    </>
  );
}
