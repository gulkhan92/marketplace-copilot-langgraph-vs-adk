import { Send, Square } from "lucide-react";
import { useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { Framework } from "./state";

export type Choice = Framework | "compare";
const MAX = 2000;

function Group<T extends string>({ label, value, options, onChange, disabled }: { label: string; value: T; options: { value: T; label: string; title?: string }[]; onChange: (v: T) => void; disabled?: boolean }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-md border border-border bg-card p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          title={o.title}
          disabled={disabled}
          onClick={() => onChange(o.value)}
          className={cn("min-h-9 rounded px-3 text-sm font-medium", value === o.value ? "bg-accent text-accent-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground")}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/**
 * The question box. Enter sends, Shift+Enter adds a line, Escape stops a running answer. Focus stays here
 * while an answer streams, so a person can type the next question or press Escape without searching for the field.
 */
export function Composer({
  choice,
  mode,
  onChoice,
  onMode,
  onSend,
  onStop,
  busy,
  unavailable = false,
  draft,
  onDraft,
}: {
  choice: Choice;
  mode: "A" | "B";
  onChoice: (c: Choice) => void;
  onMode: (m: "A" | "B") => void;
  onSend: (text: string) => void;
  onStop: () => void;
  busy: boolean;
  /** The model server is down: the question can be written but not sent. */
  unavailable?: boolean;
  draft: string;
  onDraft: (text: string) => void;
}) {
  const field = useRef<HTMLTextAreaElement>(null);
  const [touched, setTouched] = useState(false);
  const text = draft.trim();
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    setTouched(true);
    if (!text || busy || unavailable || text.length > MAX) return;
    onSend(text);
    onDraft("");
    setTouched(false);
    field.current?.focus();
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) submit();
    else if (e.key === "Escape" && busy) onStop();
  };
  return (
    <form onSubmit={submit} aria-label="Ask the copilot" className="grid gap-2 rounded-xl border border-border bg-card p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Group<Choice>
          label="Framework"
          value={choice}
          onChange={onChoice}
          options={[
            { value: "langgraph", label: "LangGraph" },
            { value: "adk", label: "Google ADK" },
            { value: "compare", label: "Compare", title: "Run both frameworks on the same question, one after the other" },
          ]}
        />
        <Group<"A" | "B"> label="Mode" value={mode} onChange={onMode} options={[{ value: "A", label: "Mode A", title: "Supervisor with specialist workers" }, { value: "B", label: "Mode B", title: "Dynamic tool selection" }]} />
      </div>
      <label className="grid gap-1">
        <span className="sr-only">Your question</span>
        <textarea
          ref={field}
          value={draft}
          onChange={(e) => onDraft(e.target.value)}
          onKeyDown={onKey}
          rows={2}
          maxLength={MAX + 200}
          placeholder="Ask about revenue, delivery, sellers or reviews, in English or Portuguese"
          aria-invalid={touched && (!text || text.length > MAX)}
          aria-describedby="composer-help"
          className="min-h-16 w-full resize-y rounded-md border border-border bg-background p-3 text-[0.9375rem]"
        />
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <p id="composer-help" className="text-caption text-muted-foreground">
          Enter sends, Shift+Enter adds a line{busy ? ", Escape stops the answer" : ""}. <span className={cn("num", text.length > MAX && "font-semibold text-danger")}>{text.length}/{MAX}</span>
        </p>
        <div className="ml-auto flex gap-2">
          {busy ? (
            <Button type="button" variant="outline" onClick={onStop}>
              <Square /> Stop
            </Button>
          ) : null}
          <Button type="submit" disabled={busy || unavailable || !text || text.length > MAX} title={unavailable ? "The language model server is not reachable" : undefined}>
            <Send /> {choice === "compare" ? "Compare" : "Ask"}
          </Button>
        </div>
      </div>
    </form>
  );
}
