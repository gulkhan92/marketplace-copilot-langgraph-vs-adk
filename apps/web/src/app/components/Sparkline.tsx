import { useId } from "react";

/**
 * A tiny trend line drawn as inline SVG. It is not interactive, so it costs no chart library: the
 * overview shows eight of them above the fold. Missing points leave a gap in the line.
 */
export function Sparkline({ values, label, className = "h-10 w-full" }: { values: (number | null)[]; label: string; className?: string }) {
  const id = useId();
  const points = values.map((v, i) => ({ v, i })).filter((p): p is { v: number; i: number } => typeof p.v === "number" && Number.isFinite(p.v));
  if (points.length < 2) return <div className={className} aria-hidden="true" />;
  const min = Math.min(...points.map((p) => p.v));
  const max = Math.max(...points.map((p) => p.v));
  const span = max - min || 1;
  const w = 100;
  const h = 32;
  const x = (i: number) => (values.length === 1 ? 0 : (i / (values.length - 1)) * w);
  const y = (v: number) => h - 3 - ((v - min) / span) * (h - 6);
  let path = "";
  let pen = false;
  values.forEach((v, i) => {
    if (typeof v !== "number") return void (pen = false);
    path += `${pen ? "L" : "M"}${x(i).toFixed(2)} ${y(v).toFixed(2)}`;
    pen = true;
  });
  const last = points[points.length - 1]!;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className={className} role="img" aria-label={label} aria-describedby={id}>
      <title id={id}>{label}</title>
      <path d={path} fill="none" stroke="var(--accent)" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
      <circle cx={x(last.i)} cy={y(last.v)} r="1.8" fill="var(--accent)" />
    </svg>
  );
}
