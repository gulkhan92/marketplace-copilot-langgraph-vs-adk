import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, RotateCw, Wrench } from "lucide-react";
import { useId, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth";
import { formatDecimal, formatNumber } from "../format";
import type { RunDetail } from "./api";
import type { TraceEntry, Turn } from "./state";

const SQL_KEYS = ["sql", "statement", "query_sql", "generated_sql"];

/** Steps stored for a finished run, as trace entries (the stored payload is the entry itself). */
export function entriesFromRun(run: RunDetail): TraceEntry[] {
  return run.steps.map((s) => {
    const p = s.payload as Partial<TraceEntry> & { detail?: Record<string, unknown> };
    return {
      seq: s.seq,
      type: p.type ?? s.event_type,
      name: p.name ?? s.event_type,
      node: p.node ?? s.node,
      duration_ms: p.duration_ms ?? s.duration_ms ?? 0,
      tokens_in: p.tokens_in ?? 0,
      tokens_out: p.tokens_out ?? 0,
      ok: p.ok ?? true,
      detail: p.detail ?? {},
    };
  });
}

const TYPE_VARIANT: Record<string, "neutral" | "accent" | "warning" | "danger" | "success"> = {
  guard: "neutral",
  llm: "accent",
  plan: "accent",
  tool: "success",
  worker: "neutral",
  fallback: "warning",
  verify: "neutral",
  compose: "neutral",
  error: "danger",
};

export const totalTokens = (trace: TraceEntry[]) => trace.reduce((n, t) => n + t.tokens_in + t.tokens_out, 0);

function Step({ entry, showSql }: { entry: TraceEntry; showSql: boolean }) {
  const sql = SQL_KEYS.map((k) => entry.detail[k]).find((v) => typeof v === "string") as string | undefined;
  const rest = Object.fromEntries(Object.entries(entry.detail).filter(([k]) => !SQL_KEYS.includes(k)));
  const hasDetail = Object.keys(rest).length > 0 || !!sql;
  return (
    <li className="rounded-md border border-border p-2" data-testid="trace-step">
      <details>
        <summary className="flex cursor-pointer flex-wrap items-center gap-2 text-sm marker:content-none">
          <span className="num w-6 text-muted-foreground">{entry.seq}</span>
          <Badge variant={TYPE_VARIANT[entry.type] ?? "neutral"}>{entry.type}</Badge>
          <span className="font-medium">{entry.name}</span>
          {entry.node ? <span className="text-caption text-muted-foreground">{entry.node}</span> : null}
          {!entry.ok ? <Badge variant="danger">failed</Badge> : null}
          {/repair|retry/i.test(entry.name) ? <Badge variant="warning"><RotateCw className="size-3" /> retry</Badge> : null}
          {entry.type === "fallback" ? <Badge variant="warning">fallback</Badge> : null}
          <span className="num ml-auto text-caption text-muted-foreground">
            {formatDecimal(entry.duration_ms)} ms{entry.tokens_in + entry.tokens_out ? ` | ${formatNumber(entry.tokens_in)} in, ${formatNumber(entry.tokens_out)} out` : ""}
          </span>
        </summary>
        {hasDetail ? (
          <div className="mt-2 grid gap-2">
            {Object.keys(rest).length ? <pre className="max-h-48 overflow-auto rounded bg-muted p-2 font-mono text-xs">{JSON.stringify(rest, null, 2)}</pre> : null}
            {sql ? (
              showSql ? (
                <div>
                  <p className="text-caption font-semibold">Generated SQL</p>
                  <pre className="max-h-48 overflow-auto rounded bg-muted p-2 font-mono text-xs" data-testid="trace-sql">{sql}</pre>
                </div>
              ) : (
                <p className="text-caption text-muted-foreground">The generated SQL is hidden for your role.</p>
              )
            ) : null}
          </div>
        ) : null}
      </details>
    </li>
  );
}

/**
 * The execution trace of one run: what was asked and how it was understood, the plan, every step with its
 * duration, tokens and arguments, retries and fallback markers, and the generated SQL for roles that may see it.
 * It is collapsed by default and reads the stored steps when the turn comes from a saved conversation.
 */
export function TracePanel({ turn, defaultOpen = false }: { turn: Turn; defaultOpen?: boolean }) {
  const { api, user } = useAuth();
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  const showSql = user?.role === "admin" || user?.role === "analyst";
  const stored = useQuery({
    queryKey: ["run", user?.user_id, turn.runId],
    queryFn: () => api<RunDetail>(`/api/v1/copilot/runs/${turn.runId}`),
    enabled: open && turn.trace.length === 0 && !!turn.runId && turn.status !== "queued" && turn.status !== "running",
    staleTime: 5 * 60_000,
  });
  const trace = turn.trace.length ? turn.trace : stored.data ? entriesFromRun(stored.data) : [];
  const metrics = turn.metrics ?? stored.data?.metrics ?? null;
  const total = metrics && typeof metrics.total_ms === "number" ? metrics.total_ms : trace.reduce((n, t) => n + t.duration_ms, 0);
  return (
    <div role="group" aria-label="Execution trace" className="rounded-lg border border-border bg-card">
      <h3 className="m-0">
        <button type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)} className="flex min-h-11 w-full items-center gap-2 px-3 text-left text-sm font-semibold">
          {open ? <ChevronDown aria-hidden="true" className="size-4" /> : <ChevronRight aria-hidden="true" className="size-4" />}
          <Wrench aria-hidden="true" className="size-4 text-muted-foreground" />
          Execution trace
          <span className="num ml-auto font-normal text-muted-foreground">{trace.length ? `${trace.length} steps, ${formatDecimal(total / 1000, 1)} s` : ""}</span>
        </button>
      </h3>
      {open ? (
        <div id={id} className="grid gap-3 border-t border-border p-3 text-sm">
          <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[10rem_1fr]">
            <dt className="text-muted-foreground">Original query</dt>
            <dd>{turn.question}</dd>
            <dt className="text-muted-foreground">Rephrased query</dt>
            <dd>{turn.plan?.rephrased_query ?? "Not rephrased"}</dd>
            <dt className="text-muted-foreground">Language</dt>
            <dd>{turn.plan?.language ?? turn.answer?.language ?? "unknown"}</dd>
            <dt className="text-muted-foreground">Plan</dt>
            <dd>
              {turn.plan ? (
                <>
                  <Badge variant="accent">{turn.plan.intent}</Badge> <span className="text-muted-foreground">decided by {turn.plan.source === "router" ? "the rule-based router (fallback)" : turn.plan.source}</span>
                  <ol className="mt-1 list-decimal pl-5">
                    {turn.plan.tasks.map((t) => (
                      <li key={t.task_id}><strong>{t.worker}</strong>: {t.instruction}</li>
                    ))}
                  </ol>
                </>
              ) : (
                "No plan was made."
              )}
            </dd>
            <dt className="text-muted-foreground">Model</dt>
            <dd>{turn.model ?? stored.data?.model ?? "unknown"}, {turn.framework === "adk" ? "Google ADK" : "LangGraph"}, mode {turn.mode}</dd>
            <dt className="text-muted-foreground">Totals</dt>
            <dd className="num">{formatDecimal(total)} ms, {formatNumber(totalTokens(trace))} tokens, {trace.filter((t) => t.type === "llm").length} model calls</dd>
          </dl>
          {stored.isPending && turn.trace.length === 0 && turn.runId && open && turn.status !== "running" ? <Skeleton className="h-24 w-full" /> : null}
          {stored.isError ? <p role="alert" className="text-danger">The stored steps could not be loaded.</p> : null}
          {trace.length ? (
            <ol className="grid gap-1.5" aria-label="Steps">
              {trace.map((e) => <Step key={e.seq} entry={e} showSql={showSql} />)}
            </ol>
          ) : !stored.isPending ? (
            <p className="text-muted-foreground">No steps were recorded.</p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
