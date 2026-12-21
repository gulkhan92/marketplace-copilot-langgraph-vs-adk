import { Skeleton } from "@/components/ui/skeleton";
import { formatInt, formatMonthYear } from "@/lib/format";
import { usePublicStats } from "@/lib/queries";

/** Numbers come from the database through /public/stats. Nothing here is hardcoded. */
export function StatsBand() {
  const { data, isPending, isError } = usePublicStats();
  const items = data
    ? [
        { label: "Orders analyzed", value: data.orders },
        { label: "Sellers", value: data.sellers },
        { label: "States covered", value: data.states },
        { label: "Written reviews", value: data.written_reviews },
      ]
    : [];
  return (
    <section aria-labelledby="stats-title" className="border-y border-border bg-card">
      <div className="container-page py-10">
        <h2 id="stats-title" className="sr-only">
          The data behind the demonstration
        </h2>
        {isError ? (
          <p role="status" className="min-h-[7.5rem] py-6 text-center text-muted-foreground">
            Dataset statistics are unavailable right now.
          </p>
        ) : (
          <dl className="grid min-h-[7.5rem] grid-cols-2 gap-6 lg:grid-cols-4">
            {isPending
              ? Array.from({ length: 4 }, (_, i) => (
                  <div key={i} className="grid gap-3" data-testid="stat-skeleton">
                    <Skeleton className="h-10 w-28" />
                    <Skeleton className="h-4 w-32" />
                  </div>
                ))
              : items.map((item) => (
                  <div key={item.label}>
                    <dd className="num text-h1 text-primary">{formatInt(item.value)}</dd>
                    <dt className="text-sm text-muted-foreground">{item.label}</dt>
                  </div>
                ))}
          </dl>
        )}
        {data ? (
          <p className="mt-6 text-caption text-muted-foreground">
            {data.period ? `Orders from ${formatMonthYear(data.period.date_from)} to ${formatMonthYear(data.period.date_to)}. ` : ""}
            {data.note} Source: {data.source}.
          </p>
        ) : null}
      </div>
    </section>
  );
}
