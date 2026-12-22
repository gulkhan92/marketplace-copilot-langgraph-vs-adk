import { Check, ChevronDown, Search } from "lucide-react";
import { useId, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

export type Option = { value: string; label: string; hint?: string };

/** A searchable multiple choice in a popover. Selected values are applied immediately. */
export function MultiSelect({
  label,
  options,
  value,
  onChange,
  disabled,
  placeholder = "All",
  searchLabel,
}: {
  label: string;
  options: Option[];
  value: string[];
  onChange: (next: string[]) => void;
  disabled?: boolean;
  placeholder?: string;
  searchLabel?: string;
}) {
  const [query, setQuery] = useState("");
  const listId = useId();
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? options.filter((o) => o.label.toLowerCase().includes(q) || o.value.toLowerCase().includes(q)) : options;
  }, [options, query]);
  const labelOf = (v: string) => options.find((o) => o.value === v)?.label ?? v;
  const summary = value.length === 0 ? placeholder : value.length === 1 ? labelOf(value[0]!) : `${value.length} selected`;
  const toggle = (v: string) => onChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v]);
  return (
    <Popover onOpenChange={(open) => !open && setQuery("")}>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" disabled={disabled} className={cn("max-w-[14rem] justify-between gap-2 font-medium", value.length > 0 && "border-accent")} aria-label={`${label}: ${summary}`}>
          <span className="text-muted-foreground">{label}</span>
          <span className="truncate">{summary}</span>
          <ChevronDown aria-hidden="true" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-80 p-0">
        <div className="flex items-center gap-2 border-b border-border px-3">
          <Search aria-hidden="true" className="size-4 text-muted-foreground" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={searchLabel ?? `Search ${label.toLowerCase()}`}
            aria-label={searchLabel ?? `Search ${label.toLowerCase()}`}
            className="h-11 w-full bg-transparent text-sm outline-none placeholder:text-muted-foreground"
          />
        </div>
        <ul id={listId} className="max-h-64 overflow-y-auto p-1" aria-label={label}>
          {shown.length === 0 ? <li className="px-3 py-4 text-sm text-muted-foreground">No matches.</li> : null}
          {shown.map((o) => {
            const selected = value.includes(o.value);
            return (
              <li key={o.value}>
                <button
                  type="button"
                  role="checkbox"
                  aria-checked={selected}
                  onClick={() => toggle(o.value)}
                  className="flex min-h-10 w-full items-center gap-2 rounded-md px-2 text-left text-sm hover:bg-muted"
                >
                  <span className={cn("grid size-5 shrink-0 place-items-center rounded border", selected ? "border-accent bg-accent text-accent-foreground" : "border-border")}>
                    {selected ? <Check aria-hidden="true" className="size-3.5" /> : null}
                  </span>
                  <span className="min-w-0 flex-1 truncate">{o.label}</span>
                  {o.hint ? <span className="num text-caption text-muted-foreground">{o.hint}</span> : null}
                </button>
              </li>
            );
          })}
        </ul>
        <div className="flex items-center justify-between border-t border-border px-3 py-2">
          <span className="text-caption text-muted-foreground">{value.length} selected</span>
          <Button variant="ghost" size="sm" disabled={value.length === 0} onClick={() => onChange([])}>
            Clear
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
