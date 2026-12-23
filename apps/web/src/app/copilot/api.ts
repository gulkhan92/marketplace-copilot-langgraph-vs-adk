import type { Answer, ChartSpec, Citation, Framework, Plan, TraceEntry } from "./state";

export type ConversationSummary = { conversation_id: string; title: string | null; created_at: string; messages: Message[] };
export type Message = {
  message_id: string;
  role: "user" | "assistant";
  content: string;
  payload: { run_id?: string; framework?: Framework; mode?: "A" | "B"; answer?: Answer & { charts?: ChartSpec[]; citations?: Citation[] } };
  created_at: string;
};
export type RunSummary = {
  framework: Framework;
  run_id: string;
  status: string;
  plan: Plan | null;
  answer: Answer | null;
  charts: ChartSpec[];
  citations: Citation[];
  metrics: Record<string, number | string | null>;
  trace: TraceEntry[];
  error: { code: string; message: string } | null;
};
export type CompareResponse = { conversation_id: string; mode: "A" | "B"; timing_note: string; runs: RunSummary[] };
export type RunDetail = {
  run_id: string;
  conversation_id: string | null;
  framework: Framework;
  mode: "A" | "B";
  model: string;
  status: string;
  query: string;
  metrics: Record<string, unknown>;
  steps: { seq: number; event_type: string; node: string | null; duration_ms: number | null; payload: Record<string, unknown> }[];
};
export type Example = { id: string; text: string; language: string; category: string };
export type ReviewDetail = {
  id: number;
  title: string | null;
  text: string;
  score: number;
  language: string;
  state: string | null;
  category: string | null;
  created_at: string | null;
  sentiment: string | null;
  topic: string | null;
};

export type CopilotStatus = {
  available: boolean;
  llm: { status: "up" | "down" | "unchecked"; model: string; detail: string | null };
  frameworks: string[];
  queue: { running: number; waiting: number; max_concurrent: number; max_queue: number };
};
