import { useState } from "react";
import { Button } from "@/components/ui/button";
import { useDashboard, useMetricQuery } from "../dashboard";
import { chartGrain } from "../filters";
import { formatBRL, formatNumber } from "../format";
import { ChartCard } from "../components/ChartCard";
import { FilterBar } from "../components/FilterBar";
import { PageHeader } from "../components/PageHeader";
import { categoryBarOption, categoryTreemapOption, donutOption, forecastOption, heatmapOption, installmentsOption, priceFreightOption, revenueTrendOption } from "../charts/options";
import type { BreakdownResponse, ForecastResponse, HeatmapResponse, TimeseriesResponse } from "../types";

function Toggle<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: { value: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-md border border-border p-0.5">
      {options.map((o) => (
        <Button key={o.value} variant={value === o.value ? "accent" : "ghost"} size="sm" role="radio" aria-checked={value === o.value} onClick={() => onChange(o.value)} className="h-8 px-2.5">
          {o.label}
        </Button>
      ))}
    </div>
  );
}

export default function Revenue() {
  const { range, filters } = useDashboard();
  const [grain, setGrain] = useState<"auto" | "week" | "month">("auto");
  const [average, setAverage] = useState(true);
  const [view, setView] = useState<"bar" | "treemap">("bar");
  const used = grain === "auto" ? (chartGrain(range) === "day" ? "week" : chartGrain(range)) : grain;
  const trend = useMetricQuery<TimeseriesResponse>("/api/v1/analytics/revenue/timeseries", { metric: "gmv", grain: used }, { compare: true });
  const freight = useMetricQuery<TimeseriesResponse>("/api/v1/analytics/revenue/timeseries", { metric: "freight_revenue", grain: used });
  const forecast = useMetricQuery<ForecastResponse>("/api/v1/analytics/forecast", { metric: "gmv", horizon: 3 });
  const categories = useMetricQuery<BreakdownResponse>("/api/v1/analytics/revenue/by-category", { limit: 20 });
  const payments = useMetricQuery<BreakdownResponse>("/api/v1/analytics/revenue/by-payment");
  const installments = useMetricQuery<BreakdownResponse>("/api/v1/analytics/revenue/installments");
  const heat = useMetricQuery<HeatmapResponse>("/api/v1/analytics/orders/heatmap", { metric: "orders" });

  return (
    <>
      <PageHeader title="Revenue" path="/app/revenue" description="How revenue develops over time, what drives it, and how customers pay." />
      <FilterBar page="revenue" />
      <ChartCard
        title="Revenue over time"
        description={
          <>
            GMV by {used}, with a moving average{filters.compare === "previous_year" ? " and the previous year laid over it" : ""}. The marker is the highest {used}.
          </>
        }
        query={trend}
        isEmpty={(d) => d.points.every((p) => !p.value)}
        build={(d, t) => revenueTrendOption(d, t, { average, compare: true })}
        label={(d) => `Line chart of GMV by ${d.grain}, ${d.points.length} points, total ${formatBRL(d.total, true)}`}
        csv={(d) => ({ columns: ["period", "gmv", "moving_average", "comparison"], rows: d.points.map((p) => ({ period: p.period, gmv: p.value, moving_average: p.moving_average, comparison: p.comparison })) })}
        actions={
          <>
            <Toggle label="Grain" value={grain} onChange={setGrain} options={[{ value: "auto", label: "Auto" }, { value: "week", label: "Weekly" }, { value: "month", label: "Monthly" }]} />
            <Toggle label="Moving average" value={average ? "on" : "off"} onChange={(v) => setAverage(v === "on")} options={[{ value: "on", label: "Average on" }, { value: "off", label: "Off" }]} />
          </>
        }
        height={340}
        footer={trend.data ? `Total ${formatBRL(trend.data.total, true)}${trend.data.comparison_total !== null ? `; comparison period ${formatBRL(trend.data.comparison_total, true)}` : ""}.` : undefined}
      />
      <ChartCard
        title="Three-month forecast (indicative)"
        description="A statistical projection of monthly GMV from the history, with 80% and 95% intervals. It is an estimate, not a commitment."
        query={forecast}
        isEmpty={(d) => d.forecast.length === 0}
        emptyText="There is not enough monthly history under these filters to forecast."
        build={forecastOption}
        label={(d) => `Line chart of monthly GMV with a ${d.forecast.length}-month forecast and prediction intervals`}
        csv={(d) => ({ columns: ["period", "type", "value", "lower_80", "upper_80", "lower_95", "upper_95"], rows: [...d.history.map((h) => ({ period: h.period, type: "actual", value: h.value })), ...d.forecast.map((p) => ({ ...p, type: "forecast" }))] })}
        footer={forecast.data ? `${forecast.data.model} model fitted on ${forecast.data.history_months} months. ${forecast.data.note}` : undefined}
        height={320}
      />
      <div className="grid gap-4 xl:grid-cols-2">
        <ChartCard
          title="Revenue by category"
          description="GMV of the biggest product categories."
          query={categories}
          isEmpty={(d) => d.rows.length === 0}
          build={view === "bar" ? categoryBarOption : categoryTreemapOption}
          label={(d) => `${view === "bar" ? "Bar chart" : "Treemap"} of GMV by category; the largest is ${d.rows[0]?.key}`}
          csv={(d) => ({ columns: ["category", "gmv", "share", "orders"], rows: d.rows.map((r) => ({ category: r.key, gmv: r.value, share: r.share, orders: r.orders })) })}
          actions={<Toggle label="Chart type" value={view} onChange={setView} options={[{ value: "bar", label: "Bars" }, { value: "treemap", label: "Treemap" }]} />}
          height={380}
        />
        <ChartCard
          title="Payment method mix"
          description="Share of payment value by payment type."
          query={payments}
          isEmpty={(d) => d.rows.length === 0}
          build={donutOption}
          label={(d) => `Donut chart of payment value by type; the largest is ${d.rows[0]?.key}`}
          csv={(d) => ({ columns: ["payment_type", "value", "share"], rows: d.rows.map((r) => ({ payment_type: r.key, value: r.value, share: r.share })) })}
          height={380}
        />
        <ChartCard
          title="Orders by number of installments"
          description="How many orders are paid in one payment or in instalments."
          query={installments}
          isEmpty={(d) => d.rows.length === 0}
          build={installmentsOption}
          label={(d) => `Bar chart of orders by number of installments, ${formatNumber(d.rows.reduce((s, r) => s + (r.value ?? 0), 0))} orders`}
          csv={(d) => ({ columns: ["installments", "orders"], rows: d.rows.map((r) => ({ installments: r.key, orders: r.value })) })}
          height={320}
        />
        <ChartCard
          title="Item price and freight"
          description="Revenue from item prices (GMV) and from freight, stacked by period."
          query={{ data: trend.data && freight.data ? { price: trend.data, freight: freight.data } : undefined, isPending: trend.isPending || freight.isPending, isError: trend.isError || freight.isError, error: trend.error ?? freight.error, refetch: () => (trend.isError ? trend.refetch() : freight.refetch()) }}
          isEmpty={(d) => d.price.points.every((p) => !p.value)}
          build={(d, t) => priceFreightOption(d.price, d.freight, t)}
          label={(d) => `Stacked bar chart of item price and freight by ${d.price.grain}`}
          csv={(d) => ({ columns: ["period", "gmv", "freight"], rows: d.price.points.map((p, i) => ({ period: p.period, gmv: p.value, freight: d.freight.points[i]?.value })) })}
          height={320}
        />
      </div>
      <ChartCard
        title="When customers order"
        description="Orders by weekday and hour of day, in São Paulo time. Darker means more orders."
        query={heat}
        isEmpty={(d) => d.max === 0}
        build={heatmapOption}
        label={(d) => `Heatmap of orders by weekday and hour, busiest cell ${formatNumber(d.max)} orders`}
        csv={(d) => ({ columns: ["weekday", "hour", "orders"], rows: d.matrix.flatMap((row, y) => row.map((v, x) => ({ weekday: d.weekdays[y], hour: d.hours[x], orders: v }))) })}
        height={360}
      />
    </>
  );
}
