import { useState } from "react";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth";
import { useApiQuery, useDashboard, useMetricQuery } from "../dashboard";
import { chartGrain, toApiParams } from "../filters";
import { formatBRL, formatDecimal, formatNumber, formatPercent, shortId } from "../format";
import { ChartCard } from "../components/ChartCard";
import { FilterBar } from "../components/FilterBar";
import { PageHeader } from "../components/PageHeader";
import { SellerTable } from "../components/SellerTable";
import { categoryBarOption, paretoOption, sellerTrendOption } from "../charts/options";
import type { BreakdownResponse, KpiResponse, ParetoResponse, SellerRow, TimeseriesResponse, TopSellersResponse } from "../types";

function SellerDetail({ seller, onClose }: { seller: SellerRow; onClose: () => void }) {
  const { filters, range } = useDashboard();
  const grain = chartGrain(range) === "day" ? "week" : chartGrain(range);
  // The detail is about this seller, so the global seller filter is replaced by it.
  const params = { ...toApiParams({ ...filters, seller: [seller.seller_id] }, range) };
  const trend = useApiQuery<TimeseriesResponse>("/api/v1/analytics/revenue/timeseries", { ...params, metric: "gmv", grain }, { enabled: !!range });
  const kpis = useApiQuery<KpiResponse>("/api/v1/analytics/kpis", params, { enabled: !!range });
  const cats = useApiQuery<BreakdownResponse>("/api/v1/analytics/revenue/by-category", { ...params, limit: 5 }, { enabled: !!range });
  const pick = (name: string) => kpis.data?.kpis.find((k) => k.metric.name === name)?.value ?? null;
  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-[min(40rem,100%)]">
        <SheetTitle className="text-h4">Seller {shortId(seller.seller_id)}</SheetTitle>
        <SheetDescription className="break-all font-mono text-xs">{seller.seller_id}</SheetDescription>
        <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4" aria-busy={kpis.isPending}>
          {[
            ["GMV", kpis.data ? formatBRL(pick("gmv"), true) : null],
            ["Orders", kpis.data ? formatNumber(pick("orders")) : null],
            ["On time", kpis.data ? formatPercent(pick("on_time_rate"), 0) : null],
            ["Review score", kpis.data ? formatDecimal(pick("avg_review_score"), 2) : null],
          ].map(([label, value]) => (
            <div key={label} className="rounded-lg border border-border p-3">
              <dt className="text-caption text-muted-foreground">{label}</dt>
              <dd className="num text-lg font-bold">{value ?? <Skeleton className="h-6 w-16" />}</dd>
            </div>
          ))}
        </dl>
        <div className="mt-4 grid gap-4">
          <ChartCard title="GMV over time" headingLevel={3} query={trend} isEmpty={(d) => d.points.every((p) => !p.value)} build={(d, t) => sellerTrendOption(d.points, d.grain, t)} label={(d) => `Line chart of this seller's GMV by ${d.grain}`} csv={(d) => ({ columns: ["period", "gmv"], rows: d.points.map((p) => ({ period: p.period, gmv: p.value })) })} height={240} />
          <ChartCard title="Top categories" headingLevel={3} query={cats} isEmpty={(d) => d.rows.length === 0} build={categoryBarOption} label={(d) => `Bar chart of this seller's top categories; the largest is ${d.rows[0]?.key}`} csv={(d) => ({ columns: ["category", "gmv", "share"], rows: d.rows.map((r) => ({ category: r.key, gmv: r.value, share: r.share })) })} height={240} />
        </div>
      </SheetContent>
    </Sheet>
  );
}

export default function Sellers() {
  const { user } = useAuth();
  const [open, setOpen] = useState<SellerRow | null>(null);
  const top = useMetricQuery<TopSellersResponse>("/api/v1/analytics/sellers/top", { limit: 100, with_trend: true }, { skip: ["seller_id"] });
  const pareto = useMetricQuery<ParetoResponse>("/api/v1/analytics/sellers/pareto", {}, { skip: ["state", "category", "seller_id"] });
  const own = user?.role === "seller";
  return (
    <>
      <PageHeader title="Sellers" path="/app/sellers" description={own ? "Your own seller account. Other sellers are never shown to you." : "Who sells the most, how concentrated revenue is, and how each seller performs."} />
      <FilterBar page="sellers" />
      <section aria-label="Seller leaderboard" className="grid gap-3 rounded-xl border border-border bg-card p-4 shadow-elev-1">
        <h2 className="text-h4">Leaderboard</h2>
        {top.isPending ? <Skeleton className="h-96 w-full" /> : null}
        {top.isError ? <p role="alert" className="text-danger">The leaderboard could not be loaded. {top.error.message}</p> : null}
        {top.data && top.data.sellers.length === 0 ? <p className="text-muted-foreground">No sellers have orders under these filters.</p> : null}
        {top.data && top.data.sellers.length > 0 ? <SellerTable sellers={top.data.sellers} onOpen={setOpen} /> : null}
      </section>
      <ChartCard
        title="Revenue concentration"
        description={pareto.data ? `The top 10% of sellers bring in ${formatPercent(pareto.data.top_10pct_share, 0)} of all revenue.` : "Cumulative share of revenue by seller rank."}
        query={pareto}
        isEmpty={(d) => d.points.length === 0}
        build={paretoOption}
        label={(d) => `Pareto curve for ${formatNumber(d.sellers)} sellers; the top 10 percent hold ${formatPercent(d.top_10pct_share, 0)} of revenue`}
        csv={(d) => ({ columns: ["seller_rank", "seller_rank_pct", "cumulative_share", "revenue"], rows: d.points.map((p) => ({ ...p })) })}
        footer={pareto.data?.note}
        height={340}
      />
      {open ? <SellerDetail seller={open} onClose={() => setOpen(null)} /> : null}
    </>
  );
}
