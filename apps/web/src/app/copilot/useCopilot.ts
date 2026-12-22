import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { CompareResponse, ConversationSummary, Message } from "./api";
import { readEvents, StreamError } from "./sse";
import { applyEvent, newTurn, type Framework, type Turn } from "./state";

type Action =
  | { type: "add"; turn: Turn }
  | { type: "event"; id: string; name: string; data: Record<string, unknown> }
  | { type: "patch"; id: string; patch: Partial<Turn> }
  | { type: "reset"; turns: Turn[] };

function reducer(turns: Turn[], action: Action): Turn[] {
  switch (action.type) {
    case "add":
      return [...turns, action.turn];
    case "event":
      return turns.map((t) => (t.id === action.id ? applyEvent(t, action.name, action.data) : t));
    case "patch":
      return turns.map((t) => (t.id === action.id ? { ...t, ...action.patch } : t));
    case "reset":
      return action.turns;
  }
}

export type CompareEntry = { id: string; question: string; status: "loading" | "done" | "failed"; result: CompareResponse | null; error: string | null };
let counter = 0;
const nextId = () => `t${Date.now().toString(36)}${(counter++).toString(36)}`;

/** Turns of a stored conversation: each assistant message carries the answer and the run it came from. */
export function turnsFromConversation(c: ConversationSummary): Turn[] {
  const turns: Turn[] = [];
  let question = "";
  for (const m of c.messages as Message[]) {
    if (m.role === "user") question = m.content;
    else {
      const p = m.payload;
      const answer = p.answer;
      const turn = newTurn(nextId(), question, p.framework ?? "langgraph", p.mode ?? "A");
      turns.push({
        ...turn,
        status: answer?.status === "refused" ? "refused" : answer?.status === "failed" ? "failed" : answer?.status === "clarify" ? "clarify" : "done",
        runId: p.run_id ?? null,
        conversationId: c.conversation_id,
        answer: answer ?? null,
        text: m.content,
        charts: answer?.charts ?? [],
        citations: answer?.citations ?? [],
      });
    }
  }
  return turns;
}

/**
 * The copilot conversation: sends a question as an event stream, folds the events into a turn,
 * and handles the ways it can end (stop, error, a lost connection that is recovered from the stored run).
 */
export function useCopilot() {
  const { api, raw } = useAuth();
  const [turns, dispatch] = useReducer(reducer, []);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [compares, setCompares] = useState<CompareEntry[]>([]);
  const aborts = useRef(new Map<string, AbortController>());
  const conversation = useRef<string | null>(null);
  conversation.current = conversationId;

  useEffect(() => () => aborts.current.forEach((c) => c.abort()), []);

  const recover = useCallback(
    async (turnId: string, runId: string | null, cid: string | null) => {
      if (!runId || !cid) return false;
      try {
        const stored = await api<ConversationSummary>(`/api/v1/copilot/conversations/${cid}`);
        const found = stored.messages.find((m) => m.role === "assistant" && m.payload.run_id === runId);
        if (!found?.payload.answer) return false;
        const [restored] = turnsFromConversation({ ...stored, messages: [{ ...stored.messages[0]!, role: "user", content: "" }, found] });
        dispatch({ type: "patch", id: turnId, patch: { status: restored!.status, answer: restored!.answer, text: restored!.text, charts: restored!.charts, citations: restored!.citations, error: null } });
        return true;
      } catch {
        return false;
      }
    },
    [api],
  );

  const send = useCallback(
    async (question: string, framework: Framework, mode: "A" | "B") => {
      const id = nextId();
      const controller = new AbortController();
      aborts.current.set(id, controller);
      dispatch({ type: "add", turn: newTurn(id, question, framework, mode) });
      let runId: string | null = null;
      let cid: string | null = conversation.current;
      let finished = false;
      try {
        const response = await raw("/api/v1/copilot/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
          body: JSON.stringify({ message: question, framework, mode, conversation_id: conversation.current ?? undefined }),
          signal: controller.signal,
        });
        await readEvents(
          response,
          ({ event, data }) => {
            const payload = data as Record<string, unknown>;
            if (event === "run_started") {
              runId = String(payload.run_id);
              cid = String(payload.conversation_id);
              setConversationId(cid);
            }
            if (event === "run_finished" || event === "error") finished = true;
            dispatch({ type: "event", id, name: event, data: payload });
          },
          controller.signal,
        );
        if (controller.signal.aborted) {
          dispatch({ type: "patch", id, patch: { status: "cancelled", node: null } });
          return;
        }
        if (!finished) throw new StreamError("The stream ended before the run finished.", "cut");
      } catch (error) {
        if (controller.signal.aborted) {
          dispatch({ type: "patch", id, patch: { status: "cancelled", node: null } });
        } else if (error instanceof StreamError && error.kind === "http") {
          const message = error.status === 429 ? `Too many questions. Wait ${error.retryAfter ?? 10} seconds.` : error.message;
          dispatch({ type: "patch", id, patch: { status: "failed", error: { code: `http_${error.status}`, message } } });
        } else if (error instanceof ApiError) {
          dispatch({ type: "patch", id, patch: { status: "failed", error: { code: "api", message: error.message } } });
        } else {
          // The connection was lost. The server keeps the run, so ask it what happened before giving up.
          dispatch({ type: "patch", id, patch: { status: "disconnected", node: null } });
          await recover(id, runId, cid);
        }
      } finally {
        aborts.current.delete(id);
      }
    },
    [raw, recover],
  );

  const stop = useCallback((id: string) => aborts.current.get(id)?.abort(), []);

  const compare = useCallback(
    async (question: string, mode: "A" | "B") => {
      const id = nextId();
      setCompares((c) => [...c, { id, question, status: "loading", result: null, error: null }]);
      try {
        const result = await api<CompareResponse>("/api/v1/copilot/compare", { method: "POST", body: JSON.stringify({ message: question, mode, conversation_id: conversation.current ?? undefined }) });
        setConversationId(result.conversation_id);
        setCompares((c) => c.map((e) => (e.id === id ? { ...e, status: "done", result } : e)));
      } catch (error) {
        setCompares((c) => c.map((e) => (e.id === id ? { ...e, status: "failed", error: error instanceof ApiError ? error.message : "The comparison failed." } : e)));
      }
    },
    [api],
  );

  const sendFeedback = useCallback(
    async (turn: Turn, rating: 1 | -1) => {
      if (!turn.runId) return;
      dispatch({ type: "patch", id: turn.id, patch: { feedback: rating } });
      try {
        await api(`/api/v1/copilot/runs/${turn.runId}/feedback`, { method: "POST", body: JSON.stringify({ rating }) });
      } catch {
        dispatch({ type: "patch", id: turn.id, patch: { feedback: null } });
        throw new Error("Feedback could not be saved.");
      }
    },
    [api],
  );

  const open = useCallback(
    async (id: string) => {
      const stored = await api<ConversationSummary>(`/api/v1/copilot/conversations/${id}`);
      aborts.current.forEach((c) => c.abort());
      dispatch({ type: "reset", turns: turnsFromConversation(stored) });
      setCompares([]);
      setConversationId(id);
    },
    [api],
  );

  const reset = useCallback(() => {
    aborts.current.forEach((c) => c.abort());
    dispatch({ type: "reset", turns: [] });
    setCompares([]);
    setConversationId(null);
  }, []);

  return { turns, compares, conversationId, send, stop, compare, sendFeedback, open, reset, recover };
}
