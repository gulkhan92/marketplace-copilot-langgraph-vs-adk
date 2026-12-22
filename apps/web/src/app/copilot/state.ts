/** The state of one question and answer, built from the events of the stream. A pure reducer, so every state is testable. */

export type TraceEntry = {
  seq: number;
  type: string;
  name: string;
  node: string | null;
  duration_ms: number;
  tokens_in: number;
  tokens_out: number;
  ok: boolean;
  detail: Record<string, unknown>;
};
export type PlanTask = { task_id: string; worker: string; instruction: string };
export type Plan = { action: string; intent: string; rephrased_query: string | null; language: string | null; tasks: PlanTask[]; source: string };
export type ChartSpec = { kind: "line" | "bar" | "table"; title: string; x: string; y: string; unit: string; points: Record<string, unknown>[] };
export type Citation = { review_id: number; excerpt: string; language: string; score: number | null };
export type Answer = {
  status: "answered" | "clarify" | "refused" | "failed";
  language: "en" | "pt";
  markdown: string;
  route: string[];
  follow_ups: string[];
  indicative_only: boolean;
  verified: boolean;
  plan_source: string;
};
export type ToolCall = { name: string; node: string | null; done: boolean; ok?: boolean; duration_ms?: number; summary?: string };
export type Framework = "langgraph" | "adk";

/** `queued` waits for the model server, `running` streams, the rest are end states. */
export type TurnStatus = "queued" | "running" | "done" | "clarify" | "refused" | "failed" | "cancelled" | "disconnected";

export type Turn = {
  id: string;
  question: string;
  framework: Framework;
  mode: "A" | "B";
  status: TurnStatus;
  queue: { position: number; ahead: number } | null;
  node: string | null;
  retrying: boolean;
  fallback: boolean;
  runId: string | null;
  conversationId: string | null;
  model: string | null;
  plan: Plan | null;
  trace: TraceEntry[];
  tools: ToolCall[];
  text: string;
  answer: Answer | null;
  charts: ChartSpec[];
  citations: Citation[];
  needsInput: Record<string, unknown> | null;
  metrics: Record<string, unknown> | null;
  error: { code: string; message: string } | null;
  feedback: 1 | -1 | null;
};

export const newTurn = (id: string, question: string, framework: Framework, mode: "A" | "B"): Turn => ({
  id,
  question,
  framework,
  mode,
  status: "queued",
  queue: null,
  node: null,
  retrying: false,
  fallback: false,
  runId: null,
  conversationId: null,
  model: null,
  plan: null,
  trace: [],
  tools: [],
  text: "",
  answer: null,
  charts: [],
  citations: [],
  needsInput: null,
  metrics: null,
  error: null,
  feedback: null,
});

const RETRY = /repair|retry|retries|reask/i;

export const isActive = (t: Pick<Turn, "status">) => t.status === "queued" || t.status === "running";

/** Applies one event. Unknown events are ignored, so a newer server does not break an older page. */
export function applyEvent(turn: Turn, name: string, data: Record<string, unknown>): Turn {
  switch (name) {
    case "queued":
      return { ...turn, status: "queued", queue: { position: Number(data.position), ahead: Number(data.ahead) } };
    case "run_started":
      return { ...turn, status: "running", queue: null, runId: String(data.run_id), conversationId: String(data.conversation_id), model: String(data.model) };
    case "step_started":
      return { ...turn, status: "running", queue: null, node: String(data.node) };
    case "plan":
      return { ...turn, plan: data as unknown as Plan };
    case "tool_call":
      return { ...turn, tools: [...turn.tools, { name: String(data.name), node: (data.node as string | null) ?? null, done: false }] };
    case "tool_result": {
      const tools = [...turn.tools];
      const index = tools.map((t, i) => (t.name === data.name && !t.done ? i : -1)).filter((i) => i >= 0)[0];
      const result = { done: true, ok: Boolean(data.ok), duration_ms: Number(data.duration_ms), summary: String(data.summary ?? "") };
      if (index === undefined) tools.push({ name: String(data.name), node: null, ...result });
      else tools[index] = { ...tools[index]!, ...result };
      return { ...turn, tools };
    }
    case "trace": {
      const entry = data as unknown as TraceEntry;
      return {
        ...turn,
        trace: [...turn.trace, entry],
        fallback: turn.fallback || entry.type === "fallback",
        retrying: RETRY.test(entry.name) || Number(entry.detail?.attempt ?? 1) > 1 ? true : turn.retrying,
      };
    }
    case "token":
      return { ...turn, text: turn.text + String(data.text ?? "") };
    case "answer": {
      const answer = data as unknown as Answer;
      return { ...turn, answer, text: answer.markdown };
    }
    case "chart":
      return { ...turn, charts: [...turn.charts, data.chart as ChartSpec] };
    case "citations":
      return { ...turn, citations: [...turn.citations, ...((data.citations as Citation[]) ?? [])] };
    case "needs_input":
      return { ...turn, needsInput: (data.payload as Record<string, unknown>) ?? {} };
    case "run_finished": {
      const status = String(data.status);
      const answerStatus = turn.answer?.status;
      let end: TurnStatus = "done";
      if (status === "cancelled") end = "cancelled";
      else if (status === "failed" || answerStatus === "failed") end = "failed";
      else if (answerStatus === "refused") end = "refused";
      else if (answerStatus === "clarify" || turn.needsInput) end = "clarify";
      return { ...turn, status: end, node: null, retrying: false, metrics: (data.metrics as Record<string, unknown>) ?? {} };
    }
    case "error":
      return { ...turn, status: "failed", node: null, retrying: false, error: { code: String(data.code), message: String(data.message) } };
    default:
      return turn;
  }
}

/** What to tell a person (and a screen reader) about the turn right now. */
export function statusText(t: Turn): string {
  switch (t.status) {
    case "queued":
      return t.queue ? (t.queue.ahead === 0 ? "Waiting for the model server. You are next." : `Waiting for the model server. ${t.queue.ahead} ahead of you.`) : "Sending your question.";
    case "running":
      if (t.retrying) return "Retrying a step after an invalid model answer.";
      if (t.fallback) return "Using the fallback path: the model could not plan, so a rule-based route is used.";
      return t.node ? `Working: ${t.node.replace(/_/g, " ")}.` : "Working on your question.";
    case "done":
      return "Answer ready.";
    case "clarify":
      return "The copilot needs more information.";
    case "refused":
      return "The request was refused by the safety checks.";
    case "failed":
      return t.error ? `Failed: ${t.error.message}` : "The run failed.";
    case "cancelled":
      return "Stopped.";
    case "disconnected":
      return "The connection was lost before the answer finished.";
  }
}

/** Markdown of a conversation, for copy and export. Charts become their table of values. */
export function toMarkdown(turns: Turn[]): string {
  const lines: string[] = ["# Copilot conversation", ""];
  for (const t of turns) {
    lines.push(`## ${t.question}`, "", `_${t.framework === "adk" ? "Google ADK" : "LangGraph"}, mode ${t.mode}_`, "");
    lines.push(t.answer?.markdown ?? t.text ?? "", "");
    for (const chart of t.charts) {
      lines.push(`**${chart.title}**`, "", `| ${chart.x} | ${chart.y} |`, "| --- | --- |");
      for (const p of chart.points) lines.push(`| ${String(p[chart.x] ?? "")} | ${String(p[chart.y] ?? "")} |`);
      lines.push("");
    }
    if (t.citations.length) lines.push("Reviews cited:", ...t.citations.map((c) => `- #${c.review_id}: ${c.excerpt}`), "");
  }
  return lines.join("\n").trimEnd() + "\n";
}
