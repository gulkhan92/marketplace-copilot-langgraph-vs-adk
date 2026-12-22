import { ArrowDownRight, ArrowRight, ArrowUpRight, Info } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { directionOf, formatDelta, formatMetric, formatPeriod, type Direction } from "../format";
import type { Comparison, Kpi } from "../types";
import { Sparkline } from "./Sparkline";

const ICON: Record<Direction, typeof ArrowUpRight> = { up: ArrowUpRight, down: ArrowDownRight, flat: ArrowRight };
const WORD: Record<Direction, string> = { up: "up", down: "down", flat: "unchanged" };

/** Metrics where a lower value is the better outcome, so a decrease is shown as good. */
const LOWER_IS_BETTER = new Set(["delivery_days", "late_days", "carrier_handoff_days", "low_score_share", "negative_sentiment_share"]);

/**
 * A change against another period. Direction is shown by an arrow and by the sign in the text, never
 * by color alone. A change in the good direction is green, in the bad direction red; for metrics such as
 * delivery time a decrease is the good direction (see LOWER_IS_BETTER).
 */
export function Delta({ comparison, format, label, lowerIsBetter = false }: { comparison: Comparison | null; format: string; label: string; lowerIsBetter?: boolean }) {
  if (!comparison || comparison.delta === null) {
    return (
      <span className="text-caption text-muted-foreground">
        {label}: <span aria-label="not available">{"\u2014"}</span>
      </span>
    );
  }
  const direction = directionOf(comparison.delta);
  const Icon = ICON[direction];
  const text = formatDelta(comparison.delta, comparison.delta_pct, format);
  return (
    <span className="inline-flex flex-wrap items-center gap-1 text-caption">
      <span
        className={cn(
          "inline-flex items-center gap-0.5 rounded-full px-1.5 py-0.5 font-semibold",
          direction !== "flat" && (direction === "up") !== lowerIsBetter && "bg-success-soft text-success",
          direction !== "flat" && (direction === "up") === lowerIsBetter && "bg-danger-soft text-danger",
          direction === "flat" && "bg-muted text-muted-foreground",
        )}
      >
        <Icon aria-hidden="true" className="size-3.5" />
        <span className="num">{text}</span>
        <span className="sr-only">{WORD[direction]}</span>
      </span>
      <span className="text-muted-foreground">{label}</span>
    </span>
  );
}

export function KpiCard({ kpi, grain }: { kpi: Kpi; grain: string }) {
  const { metric } = kpi;
  const first = kpi.sparkline[0];
  const last = kpi.sparkline[kpi.sparkline.length - 1];
  return (
    <article aria-label={metric.label} className="flex min-w-0 flex-col gap-2 rounded-xl border border-border bg-card p-4 shadow-elev-1" data-testid="kpi-card" data-metric={metric.name}>
      <header className="flex items-center justify-between gap-2">
        <h3 className="text-caption font-semibold uppercase tracking-wide text-muted-foreground">{metric.label}</h3>
        <Tooltip>
          <TooltipTrigger asChild>
            <button type="button" className="grid size-7 place-items-center rounded-full text-muted-foreground hover:bg-muted" aria-label={`Definition of ${metric.label}`}>
              <Info aria-hidden="true" className="size-4" />
            </button>
          </TooltipTrigger>
          <TooltipContent className="max-w-sm">
            <strong className="block">{metric.label}</strong>
            {metric.description}
          </TooltipContent>
        </Tooltip>
      </header>
      {kpi.available ? (
        <>
          <p className="num text-[1.75rem] font-bold leading-tight tracking-tight" data-testid="kpi-value">
            {formatMetric(kpi.value, metric.format, metric.format === "currency_brl")}
          </p>
          <div className="grid gap-1">
            <Delta comparison={kpi.previous_period} format={metric.format} label="vs previous period" lowerIsBetter={LOWER_IS_BETTER.has(metric.name)} />
            <Delta comparison={kpi.previous_year} format={metric.format} label="vs previous year" lowerIsBetter={LOWER_IS_BETTER.has(metric.name)} />
          </div>
          <Sparkline
            values={kpi.sparkline.map((p) => p.value)}
            label={
              first && last
                ? `${metric.label} by ${grain}, from ${formatMetric(first.value, metric.format, true)} in ${formatPeriod(first.period, grain)} to ${formatMetric(last.value, metric.format, true)} in ${formatPeriod(last.period, grain)}`
                : `${metric.label} trend`
            }
          />
        </>
      ) : (
        <p className="text-sm text-muted-foreground">{kpi.reason ?? "This metric cannot be computed for the selected filters."}</p>
      )}
    </article>
  );
}

export function KpiSkeleton() {
  return (
    <div className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4" role="status" aria-label="Loading metric">
      <Skeleton className="h-4 w-24" />
      <Skeleton className="h-8 w-32" />
      <Skeleton className="h-4 w-40" />
      <Skeleton className="h-10 w-full" />
    </div>
  );
}
