import { Loader2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { formatDecimal, formatNumber } from "../format";
import type { CompareEntry } from "./useCopilot";
import type { RunSummary } from "./api";
import { ChartSpecView } from "./ChartSpecView";
import { diffLines, identical, planDifference } from "./diff";
import { Markdown } from "./Markdown";
import { totalTokens } from "./TracePanel";
import { TracePanel } from "./TracePanel";
import { newTurn, type Turn } from "./state";

const NAME = { langgraph: "LangGraph", adk: "Google ADK" } as const;

export function summaryMetrics(run: RunSummary) {
  const m = run.metrics ?? {};
  return {
    latency: typeof m.total_ms === "number" ? m.total_ms : run.trace.reduce((n, t) => n + t.duration_ms, 0),
    tokens: totalTokens(run.trace),
    steps: run.trace.length,
    llmCalls: typeof m.llm_calls === "number" ? m.llm_calls : run.trace.filter((t) => t.type === "llm").length,
  };
}

/** A run of the comparison as a turn, so the trace panel can show it. */
function asTurn(question: string, run: RunSummary, mode: "A" | "B"): Turn {
  return {
    ...newTurn(run.run_id, question, run.framework, mode),
    status: run.status === "finished" ? "done" : "failed",
    runId: run.run_id,
    plan: run.plan,
    trace: run.trace,
    answer: run.answer,
    text: run.answer?.markdown ?? "",
    charts: run.charts,
    citations: run.citations,
    metrics: run.metrics,
  };
}

function Strip({ run, other }: { run: RunSummary; other: RunSummary }) {
  const a = summaryMetrics(run);
  const b = summaryMetrics(other);
  const items = [
    { label: "Latency", value: `${formatDecimal(a.latency / 1000, 2)} s`, best: a.latency <= b.latency },
    { label: "Tokens", value: formatNumber(a.tokens), best: a.tokens <= b.tokens },
    { label: "Steps", value: formatNumber(a.steps), best: a.steps <= b.steps },
    { label: "Model calls", value: formatNumber(a.llmCalls), best: a.llmCalls <= b.llmCalls },
  ];
  return (
    <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4" aria-label={`Metrics of ${NAME[run.framework]}`}>
      {items.map((i) => (
        <div key={i.label} className="rounded-md border border-border p-2">
          <dt className="text-caption text-muted-foreground">{i.label}</dt>
          <dd className={cn("num font-semibold", i.best && "text-success")}>{i.value}{i.best ? <span className="sr-only"> (lower or equal)</span> : null}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * Two frameworks on one question, side by side: answer, plan, a diff of both, and a strip of latency, tokens
 * and steps. The runs happened one after the other, so the timings are not a controlled benchmark.
 */
export function ComparePanel({ entry, mode }: { entry: CompareEntry; mode: "A" | "B" }) {
  if (entry.status === "loading") {
    return (
      <article aria-label={`Comparison: ${entry.question}`} className="rounded-xl border border-border bg-card p-4" data-testid="compare" data-status="loading">
        <p className="mb-2 font-semibold">{entry.question}</p>
        <p className="flex items-center gap-2 text-muted-foreground" role="status"><Loader2 className="size-4 animate-spin" aria-hidden="true" /> Running LangGraph, then Google ADK. This takes about twice as long as one run.</p>
      </article>
    );
  }
  if (entry.status === "failed" || !entry.result) {
    return (
      <article aria-label={`Comparison: ${entry.question}`} className="rounded-xl border border-danger/40 bg-danger-soft p-4 text-danger" role="alert" data-testid="compare" data-status="failed">
        <p className="font-semibold">{entry.question}</p>
        <p>{entry.error ?? "The comparison failed."}</p>
      </article>
    );
  }
  const [first, second] = entry.result.runs;
  if (!first || !second) return null;
  const answerDiff = diffLines(first.answer?.markdown ?? "", second.answer?.markdown ?? "");
  const same = identical(answerDiff);
  const plans = planDifference(first.plan?.tasks.map((t) => t.worker) ?? [], second.plan?.tasks.map((t) => t.worker) ?? []);
  return (
    <article aria-label={`Comparison: ${entry.question}`} className="grid gap-4 rounded-xl border border-border bg-card p-4" data-testid="compare" data-status="done">
      <h2 className="text-h4">{entry.question}</h2>
      <div className="grid gap-4 lg:grid-cols-2">
        {[first, second].map((run, index) => (
          <div key={run.run_id} role="group" aria-label={NAME[run.framework]} className="grid content-start gap-3 rounded-lg border border-border p-3" data-testid="compare-column">
            <header className="flex flex-wrap items-center gap-2">
              <h3 className="font-semibold">{NAME[run.framework]}</h3>
              <Badge variant={run.status === "finished" ? "success" : "danger"}>{run.status}</Badge>
              {run.plan ? <Badge variant="accent">{run.plan.intent}</Badge> : null}
            </header>
            <Strip run={run} other={index === 0 ? second : first} />
            {run.error ? <p role="alert" className="text-danger">{run.error.message}</p> : null}
            {run.answer ? <Markdown className="text-[0.9375rem]">{run.answer.markdown}</Markdown> : null}
            {run.charts.map((c, i) => <ChartSpecView key={i} spec={c} />)}
            <TracePanel turn={asTurn(entry.question, run, mode)} />
          </div>
        ))}
      </div>
      <div role="group" aria-label="Differences" className="grid gap-2 rounded-lg border border-border p-3">
        <h3 className="font-semibold">What differs</h3>
        <p data-testid="plan-diff">
          <strong>Plan:</strong>{" "}
          {plans.same ? "Both chose the same workers in the same order." : `They chose different workers. Only ${NAME[first.framework]}: ${plans.onlyA.join(", ") || "none"}. Only ${NAME[second.framework]}: ${plans.onlyB.join(", ") || "none"}.`}
        </p>
        {same ? (
          <p data-testid="answer-diff"><strong>Answer:</strong> The two answers are identical.</p>
        ) : (
          <div data-testid="answer-diff">
            <p><strong>Answer:</strong> lines only in {NAME[first.framework]} are marked with a minus, lines only in {NAME[second.framework]} with a plus.</p>
            <pre className="mt-1 max-h-64 overflow-auto rounded bg-muted p-2 font-mono text-xs">
              {answerDiff.map((l, i) => (
                <span key={i} className={cn("block", l.kind === "added" && "bg-success-soft text-success", l.kind === "removed" && "bg-danger-soft text-danger")}>
                  {l.kind === "added" ? "+ " : l.kind === "removed" ? "- " : "  "}
                  {l.text}
                </span>
              ))}
            </pre>
          </div>
        )}
      </div>
      <p className="text-sm text-muted-foreground" data-testid="timing-note">{entry.result.timing_note}</p>
    </article>
  );
}
