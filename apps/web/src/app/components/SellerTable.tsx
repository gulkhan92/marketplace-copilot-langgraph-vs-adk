import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Search } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { formatBRL, formatDecimal, formatNumber, formatPercent, shortId } from "../format";
import type { SellerRow } from "../types";
import { Sparkline } from "./Sparkline";

type SortKey = "rank" | "gmv" | "orders" | "on_time_rate" | "avg_review_score" | "share";
const COLUMNS: { key: SortKey | "trend" | "seller"; label: string; align?: "right"; sortable: boolean }[] = [
  { key: "rank", label: "#", sortable: true },
  { key: "seller", label: "Seller", sortable: false },
  { key: "trend", label: "GMV trend", sortable: false },
  { key: "gmv", label: "GMV", align: "right", sortable: true },
  { key: "share", label: "Share", align: "right", sortable: true },
  { key: "orders", label: "Orders", align: "right", sortable: true },
  { key: "on_time_rate", label: "On time", align: "right", sortable: true },
  { key: "avg_review_score", label: "Score", align: "right", sortable: true },
];
const GRID = "grid grid-cols-[2.5rem_minmax(8rem,1.4fr)_minmax(5rem,1fr)_repeat(5,minmax(4.5rem,0.8fr))] items-center gap-2 px-3";
const ROW_HEIGHT = 48;
const PAGE_SIZES = [25, 50, 100];

/**
 * The seller leaderboard: sortable, filterable by id, paged, and virtualized so that only the rows in
 * view are in the document (the page can hold 100 rows with a sparkline each).
 */
export function SellerTable({ sellers, onOpen }: { sellers: SellerRow[]; onOpen: (seller: SellerRow) => void }) {
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "rank", desc: false });
  const [filter, setFilter] = useState("");
  const [pageSize, setPageSize] = useState(25);
  const [page, setPage] = useState(0);
  const scroller = useRef<HTMLDivElement>(null);

  const ranked = useMemo(() => sellers.map((s, i) => ({ ...s, rank: i + 1 })), [sellers]);
  const rows = useMemo(() => {
    const q = filter.trim().toLowerCase();
    const filtered = q ? ranked.filter((s) => s.seller_id.toLowerCase().includes(q)) : ranked;
    const dir = sort.desc ? -1 : 1;
    return [...filtered].sort((a, b) => {
      const av = (a as Record<string, unknown>)[sort.key] as number | null;
      const bv = (b as Record<string, unknown>)[sort.key] as number | null;
      if (av === null && bv === null) return 0;
      if (av === null) return 1; // missing values always last
      if (bv === null) return -1;
      return (av - bv) * dir;
    });
  }, [ranked, filter, sort]);
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const current = Math.min(page, pages - 1);
  const visible = rows.slice(current * pageSize, (current + 1) * pageSize);
  const virtual = useVirtualizer({ count: visible.length, getScrollElement: () => scroller.current, estimateSize: () => ROW_HEIGHT, overscan: 6 });
  const items = virtual.getVirtualItems();
  // jsdom and first paint have no measured height yet; render a short window so rows are never absent.
  const shown = items.length ? items : visible.slice(0, 12).map((_, index) => ({ index, start: index * ROW_HEIGHT, key: index }));

  const toggle = (key: SortKey) => setSort((s) => (s.key === key ? { key, desc: !s.desc } : { key, desc: key !== "rank" }));

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <label className="relative">
          <span className="sr-only">Filter sellers by id</span>
          <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <input value={filter} onChange={(e) => { setFilter(e.target.value); setPage(0); }} placeholder="Filter by seller id" className="h-10 w-64 rounded-md border border-border bg-card pl-9 pr-3 text-sm" />
        </label>
        <label className="flex items-center gap-2 text-sm text-muted-foreground">
          Rows per page
          <select value={pageSize} onChange={(e) => { setPageSize(Number(e.target.value)); setPage(0); }} className="h-10 rounded-md border border-border bg-card px-2 text-foreground">
            {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <p className="ml-auto text-sm text-muted-foreground" aria-live="polite">{formatNumber(rows.length)} sellers{filter ? " match" : ""}</p>
      </div>
      <div role="table" aria-label="Seller leaderboard" aria-rowcount={visible.length + 1} className="overflow-hidden rounded-lg border border-border">
        <div role="rowgroup" className="bg-muted">
          <div role="row" aria-rowindex={1} className={cn(GRID, "h-11 text-sm font-semibold")}>
            {COLUMNS.map((c) => (
              <div key={c.key} role="columnheader" aria-sort={c.sortable && sort.key === c.key ? (sort.desc ? "descending" : "ascending") : undefined} className={c.align === "right" ? "text-right" : undefined}>
                {c.sortable ? (
                  <button type="button" onClick={() => toggle(c.key as SortKey)} className={cn("inline-flex min-h-9 items-center gap-1 rounded px-1 hover:underline", c.align === "right" && "flex-row-reverse")}>
                    {c.label}
                    {sort.key === c.key ? sort.desc ? <ArrowDown aria-hidden="true" className="size-3.5" /> : <ArrowUp aria-hidden="true" className="size-3.5" /> : null}
                  </button>
                ) : c.label}
              </div>
            ))}
          </div>
        </div>
        <div ref={scroller} role="rowgroup" tabIndex={0} aria-label="Sellers" className="max-h-[28rem] overflow-y-auto">
          <div style={{ height: Math.max(virtual.getTotalSize(), visible.length ? 0 : ROW_HEIGHT), position: "relative" }}>
            {visible.length === 0 ? <p className="p-6 text-center text-muted-foreground">No seller matches this filter.</p> : null}
            {shown.map((item) => {
              const s = visible[item.index]!;
              return (
                <div key={s.seller_id} role="row" aria-rowindex={item.index + 2} className={cn(GRID, "absolute inset-x-0 border-t border-border text-sm hover:bg-muted/60")} style={{ top: 0, height: ROW_HEIGHT, transform: `translateY(${item.start}px)` }}>
                  <div role="cell" className="num text-muted-foreground">{s.rank}</div>
                  <div role="cell" className="min-w-0">
                    <button type="button" onClick={() => onOpen(s)} title={s.seller_id} aria-label={`Open details of seller ${s.seller_id}`} className="max-w-full truncate rounded px-1 font-mono text-[0.8125rem] font-semibold text-accent underline-offset-2 hover:underline">
                      {shortId(s.seller_id)}
                    </button>
                  </div>
                  <div role="cell"><Sparkline values={s.trend} label={`GMV trend of seller ${shortId(s.seller_id)}`} className="h-8 w-full" /></div>
                  <div role="cell" className="num text-right">{formatBRL(s.gmv, true)}</div>
                  <div role="cell" className="num text-right">{formatPercent(s.share)}</div>
                  <div role="cell" className="num text-right">{formatNumber(s.orders)}</div>
                  <div role="cell" className="num text-right">{formatPercent(s.on_time_rate, 0)}</div>
                  <div role="cell" className="num text-right">{formatDecimal(s.avg_review_score, 2)}</div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
      <nav aria-label="Seller pages" className="flex items-center justify-end gap-2">
        <span className="text-sm text-muted-foreground">Page {current + 1} of {pages}</span>
        <Button variant="outline" size="sm" disabled={current === 0} onClick={() => setPage(current - 1)} aria-label="Previous page"><ChevronLeft /></Button>
        <Button variant="outline" size="sm" disabled={current >= pages - 1} onClick={() => setPage(current + 1)} aria-label="Next page"><ChevronRight /></Button>
      </nav>
    </div>
  );
}
