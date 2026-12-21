import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { ChartSkeleton } from "./ChartSkeleton";

const Chart = lazy(() => import("./Chart"));

/**
 * Loads the chart library only when the chart is about to scroll into view, so pages that
 * show a chart below the fold do not pay for it up front. The placeholder has the chart's
 * height, so nothing shifts when it appears.
 */
export function LazyChart(props: { option: object; height?: number; label: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || near) return;
    if (typeof IntersectionObserver === "undefined") return setNear(true);
    const observer = new IntersectionObserver(
      (entries) => entries.some((e) => e.isIntersecting) && setNear(true),
      { rootMargin: "300px" },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [near]);
  return (
    <div ref={ref}>
      {near ? (
        <Suspense fallback={<ChartSkeleton height={props.height} />}>
          <Chart {...props} />
        </Suspense>
      ) : (
        <ChartSkeleton height={props.height} />
      )}
    </div>
  );
}
