import { CalendarRange, FilterX } from "lucide-react";
import { useMemo } from "react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { useDashboard } from "../dashboard";
import { countActive, DEFAULT_FILTERS, PRESETS, type Compare, type Preset } from "../filters";
import { formatNumber, formatRange, prettyCategory, shortId } from "../format";
import { MultiSelect } from "./MultiSelect";
import { SavedViews } from "./SavedViews";

function Segmented<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: { value: T; label: string; title?: string }[]; onChange: (v: T) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-md border border-border bg-card p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          title={o.title}
          onClick={() => onChange(o.value)}
          className={cn(
            "min-h-9 rounded px-3 text-sm font-medium transition-colors",
            value === o.value ? "bg-accent text-accent-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

const COMPARE: { value: Compare; label: string; title: string }[] = [
  { value: "none", label: "No comparison", title: "Show the selected period only" },
  { value: "previous_period", label: "Previous period", title: "Compare with the period of the same length just before" },
  { value: "previous_year", label: "Previous year", title: "Compare with the same dates one year earlier" },
];

/** The global filters. They are written to the URL, so a view can be shared by copying the address. */
export function FilterBar({ page }: { page: string }) {
  const { filters, setFilters, range, options, optionsLoading, optionsError } = useDashboard();
  const { user } = useAuth();
  const active = countActive(filters);
  const canPickSeller = user?.role === "admin" || user?.role === "analyst";
  const stateOptions = useMemo(() => (options?.states ?? []).map((s) => ({ value: s.code, label: `${s.name} (${s.code})` })), [options]);
  const categoryOptions = useMemo(() => (options?.categories ?? []).map((c) => ({ value: c.name, label: prettyCategory(c.name), hint: formatNumber(c.items) })), [options]);
  const sellerOptions = useMemo(() => (options?.sellers ?? []).map((s) => ({ value: s, label: shortId(s) })), [options]);

  if (optionsError) {
    return (
      <div role="alert" className="rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
        The filter options could not be loaded: {optionsError.message}
      </div>
    );
  }
  if (optionsLoading || !options) return <Skeleton className="h-24 w-full" />;

  const setPreset = (preset: Preset) => {
    if (preset === "custom") {
      const base = range ?? options.default_range ?? options.date_bounds;
      setFilters({ ...filters, preset, from: filters.from ?? base?.date_from, to: filters.to ?? base?.date_to });
    } else setFilters({ ...filters, preset, from: undefined, to: undefined });
  };
  const bounds = options.date_bounds;

  return (
    <section aria-label="Filters" className="grid gap-3 rounded-xl border border-border bg-card p-3 sm:p-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Segmented
          label="Date range"
          value={filters.preset}
          onChange={setPreset}
          options={[...PRESETS.map((p) => ({ value: p.value as Preset, label: p.label, title: p.hint })), { value: "custom" as Preset, label: "Custom", title: "Choose the first and last day" }]}
        />
        {filters.preset === "custom" ? (
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1.5 text-sm">
              <span className="text-muted-foreground">From</span>
              <input
                type="date"
                value={filters.from ?? ""}
                min={bounds?.date_from}
                max={filters.to ?? bounds?.date_to}
                onChange={(e) => e.target.value && setFilters({ ...filters, preset: "custom", from: e.target.value, to: filters.to ?? e.target.value })}
                className="h-9 rounded-md border border-border bg-card px-2 text-sm"
              />
            </label>
            <label className="flex items-center gap-1.5 text-sm">
              <span className="text-muted-foreground">To</span>
              <input
                type="date"
                value={filters.to ?? ""}
                min={filters.from ?? bounds?.date_from}
                max={bounds?.date_to}
                onChange={(e) => e.target.value && setFilters({ ...filters, preset: "custom", to: e.target.value, from: filters.from ?? e.target.value })}
                className="h-9 rounded-md border border-border bg-card px-2 text-sm"
              />
            </label>
          </div>
        ) : null}
        {range ? (
          <p className="flex items-center gap-1.5 text-sm text-muted-foreground" data-testid="range-text">
            <CalendarRange aria-hidden="true" className="size-4" />
            <span className="num">{formatRange(range.date_from, range.date_to)}</span>
          </p>
        ) : null}
        <div className="ml-auto flex items-center gap-2">
          <Segmented label="Comparison" value={filters.compare} onChange={(compare) => setFilters({ ...filters, compare })} options={COMPARE} />
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <MultiSelect label="State" options={stateOptions} value={filters.state} onChange={(state) => setFilters({ ...filters, state })} />
        <MultiSelect label="Category" options={categoryOptions} value={filters.category} onChange={(category) => setFilters({ ...filters, category })} />
        {canPickSeller ? <MultiSelect label="Seller" options={sellerOptions} value={filters.seller} onChange={(seller) => setFilters({ ...filters, seller })} searchLabel="Search sellers by id" /> : null}
        <Button variant="ghost" size="sm" disabled={active === 0} onClick={() => setFilters(DEFAULT_FILTERS)}>
          <FilterX /> Reset{active ? ` (${active})` : ""}
        </Button>
        <div className="ml-auto">
          <SavedViews page={page} />
        </div>
      </div>
    </section>
  );
}
