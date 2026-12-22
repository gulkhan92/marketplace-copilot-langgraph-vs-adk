import { AlertTriangle, Check, Copy, Loader2, MessageCircleQuestion, RotateCw, ShieldAlert, ThumbsDown, ThumbsUp, WifiOff } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ChartSpecView } from "./ChartSpecView";
import { Markdown } from "./Markdown";
import { isActive, statusText, type Turn } from "./state";
import { TracePanel } from "./TracePanel";

const FRAMEWORK = { langgraph: "LangGraph", adk: "Google ADK" } as const;

function StatusBadge({ turn }: { turn: Turn }) {
  const text = statusText(turn);
  switch (turn.status) {
    case "queued":
      return <Badge variant="neutral"><Loader2 className="size-3 animate-spin" aria-hidden="true" /> {text}</Badge>;
    case "running":
      return <Badge variant={turn.retrying || turn.fallback ? "warning" : "accent"}>{turn.retrying ? <RotateCw className="size-3" aria-hidden="true" /> : <Loader2 className="size-3 animate-spin" aria-hidden="true" />} {text}</Badge>;
    case "refused":
      return <Badge variant="warning"><ShieldAlert className="size-3" aria-hidden="true" /> Refused</Badge>;
    case "failed":
      return <Badge variant="danger"><AlertTriangle className="size-3" aria-hidden="true" /> Failed</Badge>;
    case "clarify":
      return <Badge variant="accent"><MessageCircleQuestion className="size-3" aria-hidden="true" /> Needs more information</Badge>;
    case "disconnected":
      return <Badge variant="warning"><WifiOff className="size-3" aria-hidden="true" /> Connection lost</Badge>;
    case "cancelled":
      return <Badge variant="neutral">Stopped</Badge>;
    default:
      return <Badge variant="success"><Check className="size-3" aria-hidden="true" /> Done</Badge>;
  }
}

/** One question and its answer, with every state the run can be in. */
export function TurnView({
  turn,
  onOpenReview,
  onFollowUp,
  onFeedback,
  onRetry,
  onRecover,
}: {
  turn: Turn;
  onOpenReview: (id: number) => void;
  onFollowUp: (text: string) => void;
  onFeedback: (turn: Turn, rating: 1 | -1) => void;
  onRetry: (turn: Turn) => void;
  onRecover: (turn: Turn) => void;
}) {
  const [copied, setCopied] = useState(false);
  const body = turn.answer?.markdown ?? turn.text;
  const active = isActive(turn);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(body);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      toast.error("The answer could not be copied.");
    }
  };
  return (
    <article aria-label={`Question: ${turn.question}`} className="grid gap-3" data-testid="turn" data-status={turn.status}>
      <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-sm bg-accent px-4 py-2 text-accent-foreground">
        <h2 className="sr-only">You asked</h2>
        <p className="whitespace-pre-wrap">{turn.question}</p>
      </div>
      <div className="grid gap-3 rounded-2xl rounded-bl-sm border border-border bg-card p-4">
        <header className="flex flex-wrap items-center gap-2 text-caption text-muted-foreground">
          <h2 className="m-0 text-caption font-semibold text-foreground">{FRAMEWORK[turn.framework]}, mode {turn.mode}</h2>
          <StatusBadge turn={turn} />
          {turn.answer?.indicative_only ? <Badge variant="warning">Indicative</Badge> : null}
          {turn.answer && !turn.answer.verified ? <Badge variant="warning" title="Some figures could not be matched to tool results">Not fully verified</Badge> : null}
        </header>
        {body ? (
          <Markdown className="text-[0.9375rem]" data-testid="answer-text" aria-busy={active}>{body}</Markdown>
        ) : active ? (
          <p className="text-muted-foreground" data-testid="waiting">{statusText(turn)}</p>
        ) : null}
        {turn.status === "refused" ? <p className="rounded-md border border-warning/40 bg-warning-soft p-3 text-sm text-warning">The safety checks refused this request before any model saw it. Nothing was run.</p> : null}
        {turn.status === "failed" && turn.error ? (
          <div role="alert" className="flex flex-wrap items-center gap-2 rounded-md border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
            <span>{turn.error.message}</span>
            <Button variant="outline" size="sm" onClick={() => onRetry(turn)}><RotateCw /> Try again</Button>
          </div>
        ) : null}
        {turn.status === "disconnected" ? (
          <div role="alert" className="flex flex-wrap items-center gap-2 rounded-md border border-warning/40 bg-warning-soft p-3 text-sm text-warning">
            <span>The connection was lost before the answer finished. The run may still have completed on the server.</span>
            <Button variant="outline" size="sm" onClick={() => onRecover(turn)}>Check for the answer</Button>
            <Button variant="outline" size="sm" onClick={() => onRetry(turn)}>Ask again</Button>
          </div>
        ) : null}
        {turn.status === "cancelled" ? <p className="text-sm text-muted-foreground">You stopped this answer.</p> : null}
        {turn.charts.map((c, i) => <ChartSpecView key={`${c.title}-${i}`} spec={c} />)}
        {turn.citations.length ? (
          <div>
            <p className="mb-1 text-caption font-semibold text-muted-foreground">Reviews cited</p>
            <ul className="flex flex-wrap gap-2" aria-label="Cited reviews">
              {turn.citations.map((c) => (
                <li key={c.review_id}>
                  <button type="button" onClick={() => onOpenReview(c.review_id)} title={c.excerpt} className="inline-flex min-h-9 max-w-xs items-center gap-1.5 rounded-full border border-border bg-muted px-3 text-sm hover:border-accent" data-testid="citation-chip">
                    <span className="num font-semibold">#{c.review_id}</span>
                    <span className="truncate text-muted-foreground">{c.excerpt}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {turn.answer?.follow_ups.length && !active ? (
          <ul className="flex flex-wrap gap-2" aria-label="Follow-up questions">
            {turn.answer.follow_ups.map((f) => (
              <li key={f}><Button variant="outline" size="sm" onClick={() => onFollowUp(f)}>{f}</Button></li>
            ))}
          </ul>
        ) : null}
        {!active && body ? (
          <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Answer actions">
            <Button variant="ghost" size="sm" onClick={copy}>{copied ? <Check /> : <Copy />} {copied ? "Copied" : "Copy"}</Button>
            {turn.runId ? (
              <>
                <Button variant={turn.feedback === 1 ? "accent" : "ghost"} size="sm" aria-pressed={turn.feedback === 1} aria-label="This answer helped" onClick={() => onFeedback(turn, 1)}><ThumbsUp /></Button>
                <Button variant={turn.feedback === -1 ? "accent" : "ghost"} size="sm" aria-pressed={turn.feedback === -1} aria-label="This answer did not help" onClick={() => onFeedback(turn, -1)}><ThumbsDown /></Button>
              </>
            ) : null}
          </div>
        ) : null}
        {turn.runId || turn.trace.length ? <TracePanel turn={turn} /> : null}
      </div>
    </article>
  );
}
