/** Inline SVG: a supervisor routes a question to three workers, then compose and verify. */
export function ArchitectureDiagram({ className }: { className?: string }) {
  const box = "fill-card stroke-border";
  return (
    <svg
      viewBox="0 0 960 420"
      role="img"
      aria-labelledby="arch-title arch-desc"
      className={className}
    >
      <title id="arch-title">Supervisor and workers</title>
      <desc id="arch-desc">
        A question passes the input guard to a supervisor. The supervisor plans and sends tasks to the analytics, reviews and forecast
        workers. Their results go to a composer and then a verifier, which returns the answer.
      </desc>
      <defs>
        <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0 10 5 0 10z" fill="var(--subtle)" />
        </marker>
      </defs>
      <g fontFamily="Inter Variable, system-ui, sans-serif" fontSize="17" fontWeight="600" fill="var(--foreground)" textAnchor="middle">
        <rect x="10" y="165" width="130" height="70" rx="12" className={box} />
        <text x="75" y="206">Question</text>
        <rect x="180" y="165" width="130" height="70" rx="12" className="fill-accent-soft stroke-accent" />
        <text x="245" y="196">Guard</text>
        <text x="245" y="218" fontSize="12" fontWeight="400">code, not a prompt</text>
        <rect x="350" y="165" width="150" height="70" rx="12" className="fill-primary stroke-primary" />
        <text x="425" y="196" fill="var(--primary-foreground)">Supervisor</text>
        <text x="425" y="218" fontSize="12" fontWeight="400" fill="var(--primary-foreground)">plans, routes</text>
        {[
          ["Analytics", "metric specs, SQL guard", 30],
          ["Reviews", "hybrid search, topics", 165],
          ["Forecast", "intervals, indicative", 300],
        ].map(([name, note, y]) => (
          <g key={name as string}>
            <rect x="560" y={y as number} width="170" height="90" rx="12" className={box} />
            <text x="645" y={(y as number) + 38}>{name}</text>
            <text x="645" y={(y as number) + 62} fontSize="12" fontWeight="400">{note}</text>
          </g>
        ))}
        <rect x="780" y="165" width="170" height="70" rx="12" className="fill-warning-soft stroke-warning" />
        <text x="865" y="196">Compose, verify</text>
        <text x="865" y="218" fontSize="12" fontWeight="400">numbers match tools</text>
      </g>
      <g stroke="var(--subtle)" strokeWidth="2" fill="none" markerEnd="url(#arr)">
        <path d="M140 200H178" />
        <path d="M310 200H348" />
        <path d="M500 200C530 200 530 75 558 75" />
        <path d="M500 200H558" />
        <path d="M500 200C530 200 530 345 558 345" />
        <path d="M730 75C760 75 760 200 778 200" />
        <path d="M730 210C750 210 760 205 778 203" />
        <path d="M730 345C760 345 760 200 778 200" />
      </g>
    </svg>
  );
}
