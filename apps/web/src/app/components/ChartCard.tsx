import { Download, ImageDown, RotateCw } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { downloadBlob, downloadCsv, fileName, svgToPng } from "../export";
import { tokensFor, type Tokens } from "../charts/theme";
import { useTheme } from "../theme";

const AppChart = lazy(() => import("../charts/AppChart"));

export type CsvSpec = { columns: string[]; rows: Record<string, unknown>[] };

type Props<T> = {
  /** The title is the one message of the chart. */
  title: string;
  description?: ReactNode;
  query: { data: T | undefined; isPending: boolean; isError: boolean; error: Error | null; refetch: () => unknown; isFetching?: boolean };
  /** Returns true when the data holds nothing to draw. */
  isEmpty?: (data: T) => boolean;
  emptyText?: string;
  build: (data: T, tokens: Tokens) => object;
  /** Builds the accessible description of the chart from its data. */
  label: (data: T) => string;
  csv?: (data: T) => CsvSpec;
  height?: number;
  headingLevel?: 2 | 3;
  footer?: ReactNode;
  actions?: ReactNode;
  className?: string;
  /** False when several cards can share a title on one page (a chat): the card is then a group, not a region landmark. */
  landmark?: boolean;
  onEvents?: Record<string, (params: unknown) => void>;
};

function useVisible(): [React.RefObject<HTMLDivElement | null>, boolean] {
  const ref = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || near) return;
    if (typeof IntersectionObserver === "undefined") return setNear(true);
    const observer = new IntersectionObserver((entries) => entries.some((e) => e.isIntersecting) && setNear(true), { rootMargin: "400px" });
    observer.observe(el);
    return () => observer.disconnect();
  }, [near]);
  return [ref, near];
}

/**
 * A card around one chart: title, description, loading skeleton, error with retry, empty state,
 * and downloads (PNG of the drawn chart, CSV of the data behind it). The chart library loads when the card
 * is about to scroll into view.
 */
export function ChartCard<T>({ title, description, query, isEmpty, emptyText = "No data for the selected filters.", build, label, csv, height = 320, headingLevel = 2, footer, actions, className, landmark = true, onEvents }: Props<T>) {
  const { mode } = useTheme();
  const [ref, near] = useVisible();
  const element = useRef<HTMLElement | null>(null);
  const setElement = useCallback((el: HTMLElement | null) => {
    element.current = el;
  }, []);
  const Heading = headingLevel === 2 ? "h2" : "h3";
  const data = query.data;
  const empty = data !== undefined && isEmpty?.(data);

  const png = async () => {
    // The chart module loads on demand, so a quick click can come before the drawing exists.
    let svg = element.current?.querySelector("svg");
    for (let waited = 0; !svg && waited < 5_000; waited += 100) {
      await new Promise((resolve) => setTimeout(resolve, 100));
      svg = element.current?.querySelector("svg");
    }
    if (!svg) return toast.error("The chart is not ready yet.");
    try {
      downloadBlob(await svgToPng(svg as SVGSVGElement, tokensFor(mode).surface), fileName(title, "png"));
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "The image could not be created.");
    }
  };
  const download = () => {
    if (!data || !csv) return;
    const spec = csv(data);
    downloadCsv(fileName(title, "csv"), spec.columns, spec.rows);
  };

  let body: ReactNode;
  if (query.isError) {
    body = (
      <div role="alert" className="grid place-items-center gap-3 p-6 text-center" style={{ minHeight: height }}>
        <p className="font-semibold text-danger">This chart could not be loaded.</p>
        <p className="max-w-md text-sm text-muted-foreground">{query.error?.message}</p>
        <Button variant="outline" size="sm" onClick={() => query.refetch()}>
          <RotateCw /> Try again
        </Button>
      </div>
    );
  } else if (query.isPending || data === undefined) {
    body = (
      <div role="status" aria-label={`Loading ${title}`}>
        <Skeleton className="w-full" style={{ height }} />
      </div>
    );
  } else if (empty) {
    body = (
      <div className="grid place-items-center p-6 text-center text-muted-foreground" style={{ minHeight: height }}>
        <p>{emptyText}</p>
      </div>
    );
  } else if (!near) {
    body = <Skeleton className="w-full" style={{ height }} aria-hidden="true" />;
  } else {
    body = (
      <Suspense fallback={<Skeleton className="w-full" style={{ height }} aria-hidden="true" />}>
        <AppChart option={build(data, tokensFor(mode))} height={height} label={label(data)} onElement={setElement} onEvents={onEvents} />
      </Suspense>
    );
  }

  return (
    <section ref={ref} role={landmark ? undefined : "group"} aria-label={title} className={cn("rounded-xl border border-border bg-card p-4 shadow-elev-1 sm:p-5", query.isFetching && !query.isPending && "opacity-90 transition-opacity", className)} data-testid="chart-card">
      <header className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <Heading className="text-h4">{title}</Heading>
          {description ? <p className="mt-0.5 text-sm text-muted-foreground">{description}</p> : null}
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-1">
          {actions}
          {data !== undefined && !empty && !query.isError ? (
            <>
              <Button variant="ghost" size="sm" onClick={png} aria-label={`Download ${title} as PNG`} title="Download PNG">
                <ImageDown />
                <span className="sr-only sm:not-sr-only">PNG</span>
              </Button>
              {csv ? (
                <Button variant="ghost" size="sm" onClick={download} aria-label={`Download ${title} as CSV`} title="Download CSV">
                  <Download />
                  <span className="sr-only sm:not-sr-only">CSV</span>
                </Button>
              ) : null}
            </>
          ) : null}
        </div>
      </header>
      {body}
      {footer ? <div className="mt-3 text-sm text-muted-foreground">{footer}</div> : null}
    </section>
  );
}
