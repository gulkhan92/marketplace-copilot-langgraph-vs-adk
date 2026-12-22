import { Info } from "lucide-react";
import { useMetricQuery } from "../dashboard";
import { formatNumber, formatPercent } from "../format";
import { ChartCard } from "../components/ChartCard";
import { FilterBar } from "../components/FilterBar";
import { PageHeader } from "../components/PageHeader";
import { cohortOption, newRepeatOption, ordersPerCustomerOption, tileMapOption } from "../charts/options";
import type { BreakdownResponse, CohortResponse, NewRepeatResponse, OrdersPerCustomerResponse } from "../types";

export default function Customers() {
  const newRepeat = useMetricQuery<NewRepeatResponse>("/api/v1/analytics/customers/new-vs-repeat", { grain: "month" }, { skip: ["category", "seller_id"] });
  const cohorts = useMetricQuery<CohortResponse>("/api/v1/analytics/customers/cohorts", { months: 12 }, { skip: ["category", "seller_id"] });
  const distribution = useMetricQuery<OrdersPerCustomerResponse>("/api/v1/analytics/customers/orders-distribution", {}, { skip: ["category", "seller_id"] });
  const geography = useMetricQuery<BreakdownResponse>("/api/v1/analytics/customers/by-state", {}, { skip: ["category", "seller_id"] });
  return (
    <>
      <PageHeader title="Customers" path="/app/customers" description="Who buys, how many come back, and where they live." />
      <FilterBar page="customers" />
      <p className="flex items-start gap-2 rounded-lg border border-border bg-card p-3 text-sm text-muted-foreground">
        <Info aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-accent" />
        <span>
          Customer views use the date and state filters. Category and seller filters apply to orders and items, not to a customer, so they are ignored here.
        </span>
      </p>
      {distribution.data ? (
        <p className="rounded-lg border border-accent/40 bg-accent-soft p-3 text-accent-soft-foreground" data-testid="repeat-finding">
          <strong>Finding:</strong> only {formatPercent(distribution.data.repeat_share, 1)} of the {formatNumber(distribution.data.customers)} customers in this range ordered more than once. A low repeat rate is a property of this public dataset (most buyers appear once), and it is shown as it is.
        </p>
      ) : null}
      <ChartCard
        title="New and repeat customers"
        description="Customers whose first order falls in the month, customers who came back, and the repeat rate."
        query={newRepeat}
        isEmpty={(d) => d.points.every((p) => !p.unique_customers)}
        build={newRepeatOption}
        label={(d) => `Stacked bars of new and repeat customers by ${d.grain} with the repeat rate as a line`}
        csv={(d) => ({ columns: ["period", "new_customers", "repeat_customers", "unique_customers", "repeat_rate"], rows: d.points.map((p) => ({ ...p })) })}
        height={340}
      />
      <div className="grid gap-4 xl:grid-cols-2">
        <ChartCard
          title="Cohort retention"
          description="Share of each month's new customers who ordered again in the following months."
          query={cohorts}
          isEmpty={(d) => d.cohorts.length === 0}
          build={cohortOption}
          label={(d) => `Heatmap of retention for ${d.cohorts.length} monthly cohorts over ${d.months} months`}
          csv={(d) => ({ columns: ["cohort", "size", ...Array.from({ length: d.months + 1 }, (_, i) => `month_${i}`)], rows: d.cohorts.map((c) => ({ cohort: c.cohort, size: c.size, ...Object.fromEntries(c.retention.map((v, i) => [`month_${i}`, v])) })) })}
          height={420}
          footer={cohorts.data?.note}
        />
        <ChartCard
          title="Orders per customer"
          description="Most customers place a single order. The count axis is logarithmic so the small groups stay visible."
          query={distribution}
          isEmpty={(d) => d.customers === 0}
          build={(d, t) => ordersPerCustomerOption(d.bins, t)}
          label={(d) => `Bar chart of customers by number of orders, ${formatNumber(d.customers)} customers`}
          csv={(d) => ({ columns: ["orders", "open_ended", "customers", "share"], rows: d.bins.map((b) => ({ ...b })) })}
          height={420}
          footer={distribution.data?.note}
        />
      </div>
      <ChartCard
        title="Customers by state"
        description="Unique customers per state; a darker tile means more customers."
        query={geography}
        isEmpty={(d) => d.rows.length === 0}
        build={(d, t) => tileMapOption(d, t, { unit: "Customers", format: (v) => formatNumber(Math.round(v)), tooltipExtra: (r) => `Repeat rate ${formatPercent(r.extra.repeat_rate ?? null)}` })}
        label={(d) => `Tile map of customers for ${d.rows.length} states; the most is in ${d.rows[0]?.label ?? d.rows[0]?.key}`}
        csv={(d) => ({ columns: ["state", "name", "customers", "share", "repeat_rate"], rows: d.rows.map((r) => ({ state: r.key, name: r.label, customers: r.value, share: r.share, repeat_rate: r.extra.repeat_rate })) })}
        height={380}
      />
    </>
  );
}
