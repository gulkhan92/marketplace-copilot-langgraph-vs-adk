import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "./api";

export type PublicStats = {
  orders: number;
  customers: number;
  sellers: number;
  reviews: number;
  written_reviews: number;
  product_categories: number;
  states: number;
  period: { date_from: string; date_to: string } | null;
  source: string;
  note: string;
};

/** Dataset-wide counts from the database. Never hardcoded: a failure shows an unavailable state. */
export function usePublicStats() {
  return useQuery({
    queryKey: ["public-stats"],
    queryFn: () => apiFetch<PublicStats>("/api/v1/public/stats"),
    staleTime: 5 * 60_000,
  });
}

export type ScoreCell = { score: number; justification: string; evidence: string[] };
export type Criterion = { key: string; title: string; weight: number; langgraph: ScoreCell; adk: ScoreCell };
export type RateSummary = { value: number | null; n: number; ci: [number, number] | null };
export type LatencySummary = { p50: number | null; p95: number | null; p50_ci: [number, number] | null; n: number };
export type CellAggregate = {
  quality: Record<string, RateSummary>;
  reliability: Record<string, RateSummary>;
  performance: { latency_ms: LatencySummary };
};
export type Footprint = {
  loc: { code: number };
  tests: number;
  complexity: { mean?: number };
  dependencies: { direct: number; unique_to_adapter: number; unique_installed_mb: number; not_installed: string[] };
};
export type Benchmark = {
  schema_version: number;
  generated_at: string;
  kind: "measured" | "stub" | "none";
  claim: string;
  model?: string;
  split?: string;
  questions?: number;
  repetitions?: number;
  cells?: { framework: "langgraph" | "adk"; mode: string; temperature: number; aggregate: CellAggregate }[];
  differences?: string[];
  footprint: { langgraph: Footprint; adk: Footprint };
  scorecard: {
    scale: string;
    basis: string;
    weighted_average: { langgraph: number; adk: number };
    criteria: Criterion[];
  };
  limitations: string[];
};

/** The published benchmark summary (docs/benchmarks/latest.json, copied at build time). */
export function useBenchmark() {
  return useQuery({
    queryKey: ["benchmark"],
    queryFn: async () => {
      const response = await fetch("/benchmarks/latest.json");
      if (!response.ok) throw new Error("benchmark summary unavailable");
      return (await response.json()) as Benchmark;
    },
    staleTime: 60 * 60_000,
  });
}
