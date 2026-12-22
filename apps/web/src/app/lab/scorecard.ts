import type { Criterion } from "@/lib/queries";

export type Weights = Record<string, number>;
export const DEFAULT_WEIGHT = 1;

export const equalWeights = (criteria: Criterion[]): Weights => Object.fromEntries(criteria.map((c) => [c.key, DEFAULT_WEIGHT]));

/**
 * The weighted average of the scores, dividing by the sum of the weights, so only their ratios
 * matter (the same rule as `packages/benchmark/weights.yaml`). All weights zero gives null: no preference to apply.
 */
export function weightedAverages(criteria: Criterion[], weights: Weights): { langgraph: number | null; adk: number | null } {
  const sum = criteria.reduce((n, c) => n + Math.max(0, weights[c.key] ?? DEFAULT_WEIGHT), 0);
  if (sum <= 0) return { langgraph: null, adk: null };
  const total = (side: "langgraph" | "adk") => criteria.reduce((n, c) => n + Math.max(0, weights[c.key] ?? DEFAULT_WEIGHT) * c[side].score, 0) / sum;
  return { langgraph: total("langgraph"), adk: total("adk") };
}

/** The criteria that move a result most when weights change: the ones where the frameworks differ most, weighted. */
export function biggestGaps(criteria: Criterion[], weights: Weights, n = 3) {
  return [...criteria]
    .map((c) => ({ key: c.key, title: c.title, gap: (c.langgraph.score - c.adk.score) * Math.max(0, weights[c.key] ?? DEFAULT_WEIGHT) }))
    .filter((g) => g.gap !== 0)
    .sort((a, b) => Math.abs(b.gap) - Math.abs(a.gap))
    .slice(0, n);
}
