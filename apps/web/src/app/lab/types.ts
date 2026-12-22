import type { LabCategory } from "./options";

export type RunRow = {
  benchmark_run_id: string;
  framework: "langgraph" | "adk";
  mode: "A" | "B";
  model: string;
  split: "dev" | "test";
  temperature: number;
  started_at: string;
  finished_at: string | null;
  results: number;
  failed: number;
  route_accuracy: number | null;
  p50_ms: number | null;
};
export type RunList = { runs: RunRow[] };
export type RunDetail = { run: RunRow; categories: LabCategory[]; latency_ms: number[]; p50_ms: number | null; p95_ms: number | null; tokens: { in: number; out: number } };
export type Failure = {
  result_id: number;
  question_id: string;
  category: string | null;
  language: string | null;
  repetition: number;
  failed_checks: string[];
  error: string | null;
  scores: Record<string, unknown>;
  metrics: Record<string, unknown>;
  question: string | null;
  expected: Record<string, unknown> | null;
  trace: Record<string, unknown>[] | null;
};
export type FailureList = { total: number; golden_available: boolean; failures: Failure[] };
export type LabStatus = { golden_available: boolean; golden_path: string; llm_reachable: boolean; running_job: Job | null; docs: string };
export type Job = { job_id: string; status: "running" | "finished" | "failed"; split: string; limit: number; frameworks: string[]; repetitions: number; started_at: string; finished_at: string | null; exit_code: number | null; output: string[] };
