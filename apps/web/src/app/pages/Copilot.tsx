import { useQuery } from "@tanstack/react-query";
import { CircleAlert, Download, PanelLeft, Sparkles } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth";
import { ComparePanel } from "../copilot/ComparePanel";
import { Composer, type Choice } from "../copilot/Composer";
import { ConversationList } from "../copilot/ConversationList";
import { ReviewPanel } from "../copilot/ReviewPanel";
import { isActive, statusText, toMarkdown } from "../copilot/state";
import { TurnView } from "../copilot/TurnView";
import { useCopilot } from "../copilot/useCopilot";
import type { CopilotStatus, Example } from "../copilot/api";
import { PageHeader } from "../components/PageHeader";
import { RequirePermission } from "../components/Forbidden";
import { downloadBlob, fileName } from "../export";

const CHOICE_KEY = "copilot-choice";
function storedChoice(): Choice {
  try {
    const v = window.localStorage.getItem(CHOICE_KEY);
    if (v === "langgraph" || v === "adk" || v === "compare") return v;
  } catch {
    /* a per-person convenience only */
  }
  return "langgraph";
}

function CopilotInner() {
  const { api, user } = useAuth();
  const copilot = useCopilot();
  const [choice, setChoice] = useState<Choice>(storedChoice);
  const [mode, setMode] = useState<"A" | "B">("A");
  const [draft, setDraft] = useState("");
  const [review, setReview] = useState<number | null>(null);
  const [listVersion, setListVersion] = useState(0);
  const [drawer, setDrawer] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const examples = useQuery({ queryKey: ["examples", user?.user_id], queryFn: () => api<{ examples: Example[] }>("/api/v1/copilot/examples"), staleTime: 10 * 60_000 });

  // The model server can be down while everything else works. The page says so before anyone
  // types, and checks again on its own (quickly while it is down, slowly otherwise).
  const status = useQuery({
    queryKey: ["copilot-status", user?.user_id],
    queryFn: () => api<CopilotStatus>("/api/v1/copilot/status"),
    refetchInterval: (q) => (q.state.data?.available === false ? 15_000 : 60_000),
    retry: false,
  });
  const unavailable = status.data?.available === false;

  const pickChoice = (c: Choice) => {
    setChoice(c);
    try {
      window.localStorage.setItem(CHOICE_KEY, c);
    } catch {
      /* ignore */
    }
  };
  const ask = useCallback(
    async (text: string, as: Choice = choice) => {
      if (as === "compare") await copilot.compare(text, mode);
      else await copilot.send(text, as, mode);
      setListVersion((v) => v + 1);
    },
    [choice, copilot, mode],
  );
  const active = copilot.turns.find(isActive);
  const comparing = copilot.compares.some((c) => c.status === "loading");
  const busy = !!active || comparing;

  // Keep the latest answer in view while it streams, without moving focus away from the question box.
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end", behavior: "auto" });
  }, [copilot.turns.length, copilot.compares.length, active?.text.length]);

  // One polite announcement per change of state (not per streamed word), for screen readers.
  const announce = active ? statusText(active) : comparing ? "Comparing both frameworks." : (() => {
    const last = copilot.turns[copilot.turns.length - 1];
    return last ? statusText(last) : "";
  })();

  const exportConversation = () => {
    downloadBlob(new Blob([toMarkdown(copilot.turns)], { type: "text/markdown;charset=utf-8" }), fileName("copilot conversation", "md"));
  };
  const copyAll = async () => {
    try {
      await navigator.clipboard.writeText(toMarkdown(copilot.turns));
      toast.success("Conversation copied");
    } catch {
      toast.error("The conversation could not be copied.");
    }
  };
  const feedback = (turn: Parameters<typeof copilot.sendFeedback>[0], rating: 1 | -1) =>
    copilot.sendFeedback(turn, rating).then(() => toast.success("Thanks for the feedback"), (e: Error) => toast.error(e.message));

  const sidebar = (
    <ConversationList
      activeId={copilot.conversationId}
      refreshKey={listVersion}
      onNew={() => {
        copilot.reset();
        setDrawer(false);
      }}
      onOpen={(id) => {
        setDrawer(false);
        void copilot.open(id).catch(() => toast.error("The conversation could not be opened."));
      }}
    />
  );
  const empty = copilot.turns.length === 0 && copilot.compares.length === 0;
  return (
    <>
      <PageHeader
        title="Copilot"
        path="/app/copilot"
        description="Ask in plain language. The answer is checked against the data, and every step is available in the trace."
        actions={
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={copyAll} disabled={empty}>Copy all</Button>
            <Button variant="outline" size="sm" onClick={exportConversation} disabled={empty}><Download /> Export</Button>
          </div>
        }
      />
      <div className="grid gap-4 lg:grid-cols-[16rem_minmax(0,1fr)]">
        <aside aria-label="Conversation history" className="hidden min-w-0 lg:block">{sidebar}</aside>
        <div className="grid min-w-0 gap-4">
          <div className="lg:hidden">
            <Sheet open={drawer} onOpenChange={setDrawer}>
              <SheetTrigger asChild>
                <Button variant="outline" size="sm"><PanelLeft /> Conversations</Button>
              </SheetTrigger>
              <SheetContent className="left-0 right-auto">
                <SheetTitle className="text-h4">Conversations</SheetTitle>
                <SheetDescription className="sr-only">Open an earlier conversation</SheetDescription>
                <div className="mt-6">{sidebar}</div>
              </SheetContent>
            </Sheet>
          </div>
          <div role="log" aria-label="Conversation" aria-live="off" className="grid min-h-64 content-start gap-6" data-testid="conversation">
            {empty ? (
              <EmptyState as="h2" icon={<Sparkles aria-hidden="true" />} title="Ask your first question">
                Try one of these, or write your own.
                <span className="mt-4 flex flex-wrap justify-center gap-2">
                  {examples.isPending ? <Skeleton className="h-9 w-64" /> : null}
                  {examples.data?.examples.map((e) => (
                    <Button key={e.id} variant="outline" size="sm" lang={e.language} onClick={() => setDraft(e.text)}>
                      {e.text}
                    </Button>
                  ))}
                  {examples.isError ? <span className="text-sm text-danger">Examples could not be loaded.</span> : null}
                </span>
              </EmptyState>
            ) : null}
            {copilot.turns.map((t) => (
              <TurnView
                key={t.id}
                turn={t}
                onOpenReview={setReview}
                onFollowUp={(q) => void ask(q)}
                onFeedback={feedback}
                onRetry={(turn) => void ask(turn.question, turn.framework)}
                onRecover={(turn) => void copilot.recover(turn.id, turn.runId, turn.conversationId).then((ok) => !ok && toast.message("The answer is not stored yet. Ask again if it does not appear."))}
              />
            ))}
            {copilot.compares.map((c) => <ComparePanel key={c.id} entry={c} mode={mode} />)}
            <div ref={end} />
          </div>
          {unavailable ? (
            <div role="alert" data-testid="llm-down" className="flex flex-wrap items-start gap-3 rounded-xl border border-danger/40 bg-danger/10 p-4 text-sm">
              <CircleAlert className="mt-0.5 size-5 shrink-0 text-danger" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <p className="font-semibold">The language model server is not reachable</p>
                <p className="mt-1 text-muted-foreground">
                  The copilot cannot answer until it is back. Dashboards, reviews and exports are not affected. This page checks again every few seconds.
                </p>
              </div>
              <Button variant="outline" size="sm" onClick={() => void status.refetch()} disabled={status.isFetching}>Check again</Button>
            </div>
          ) : null}
          <p role="status" aria-live="polite" className="sr-only" data-testid="announce">{announce}</p>
          <Composer
            choice={choice}
            mode={mode}
            onChoice={pickChoice}
            onMode={setMode}
            busy={busy}
            unavailable={unavailable}
            draft={draft}
            onDraft={setDraft}
            onSend={(text) => void ask(text)}
            onStop={() => active && copilot.stop(active.id)}
          />
        </div>
      </div>
      <ReviewPanel reviewId={review} onClose={() => setReview(null)} />
    </>
  );
}

export default function Copilot() {
  return (
    <RequirePermission permission="copilot:use" what="The copilot">
      <CopilotInner />
    </RequirePermission>
  );
}
