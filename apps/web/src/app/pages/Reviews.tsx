import { Download, Search } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth";
import { useDashboard, useMetricQuery } from "../dashboard";
import { chartGrain, toApiParams } from "../filters";
import { formatNumber, formatPercent } from "../format";
import { ChartCard } from "../components/ChartCard";
import { FilterBar } from "../components/FilterBar";
import { PageHeader } from "../components/PageHeader";
import { RequirePermission } from "../components/Forbidden";
import { ReviewCard } from "../components/ReviewCard";
import { downloadBlob, fileName } from "../export";
import { scoreDistributionOption, sentimentTrendOption, topicBarOption } from "../charts/options";
import type { ReviewSearchResponse, ScoreDistribution, SentimentTrendResponse, TopicsResponse } from "../types";
import { withQuery } from "../filters";

const SENTIMENTS = ["positive", "neutral", "negative"] as const;
const MODES = [{ value: "hybrid", label: "Hybrid (meaning and words)" }, { value: "semantic", label: "Meaning" }, { value: "keyword", label: "Keywords" }];
const EXAMPLES = ["entrega atrasou", "produto de boa qualidade", "não recebi o pedido"];

function ReviewsInner() {
  const { api, can } = useAuth();
  const { range, filters } = useDashboard();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const mode = params.get("mode") ?? "hybrid";
  const sentiment = (params.get("sentiment") ?? "").split(",").filter((s) => (SENTIMENTS as readonly string[]).includes(s));
  const topic = params.get("topic");
  const scoreMax = params.get("score_max");
  const page = Math.max(1, Number(params.get("page") ?? 1) || 1);
  const [draft, setDraft] = useState(q);
  const set = (changes: Record<string, string | null>) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      for (const [k, v] of Object.entries(changes)) (v === null || v === "" ? next.delete(k) : next.set(k, v));
      if (!("page" in changes)) next.delete("page");
      return next;
    });
  const grain = chartGrain(range) === "day" ? "week" : chartGrain(range);

  const search = useMetricQuery<ReviewSearchResponse>(
    "/api/v1/reviews/search",
    { q, mode, sentiment, topic_id: topic ? [topic] : undefined, score_max: scoreMax ?? undefined, page, page_size: 10 },
    { enabled: q.trim().length >= 2 },
  );
  const trend = useMetricQuery<SentimentTrendResponse>("/api/v1/reviews/sentiment-trend", { grain });
  const topics = useMetricQuery<TopicsResponse>("/api/v1/reviews/topics", { limit: 12 });
  const scores = useMetricQuery<ScoreDistribution>("/api/v1/reviews/score-distribution");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    set({ q: draft.trim(), topic: null });
  };
  const downloadReviews = async () => {
    const path = withQuery("/api/v1/exports/reviews.csv", { ...toApiParams(filters, range), q: q.length >= 2 ? q : undefined, score_max: scoreMax ?? undefined, limit: 200 });
    const response = await fetchCsv(api, path);
    if (response) downloadBlob(response, fileName("reviews", "csv"));
  };

  return (
    <>
      <PageHeader title="Reviews" path="/app/reviews" description="Search what customers wrote, in Portuguese or English, and see what they talk about and how they feel." />
      <FilterBar page="reviews" />
      <section aria-label="Search reviews" className="grid gap-3 rounded-xl border border-border bg-card p-4">
        <form onSubmit={submit} role="search" aria-label="Search reviews on this page" className="flex flex-wrap gap-2">
          <label className="relative min-w-60 flex-1">
            <span className="sr-only">Search text</span>
            <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Search the reviews, e.g. entrega atrasou" minLength={2} maxLength={300} className="h-11 w-full rounded-md border border-border bg-background pl-9 pr-3" />
          </label>
          <label className="flex items-center gap-2 text-sm">
            <span className="text-muted-foreground">Mode</span>
            <select value={mode} onChange={(e) => set({ mode: e.target.value })} className="h-11 rounded-md border border-border bg-background px-2">
              {MODES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          </label>
          <Button type="submit" disabled={draft.trim().length < 2}>Search</Button>
        </form>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted-foreground">Sentiment</span>
          {SENTIMENTS.map((s) => {
            const on = sentiment.includes(s);
            return (
              <Button key={s} variant={on ? "accent" : "outline"} size="sm" aria-pressed={on} onClick={() => set({ sentiment: (on ? sentiment.filter((x) => x !== s) : [...sentiment, s]).join(",") })}>{s}</Button>
            );
          })}
          <Button variant={scoreMax === "2" ? "accent" : "outline"} size="sm" aria-pressed={scoreMax === "2"} onClick={() => set({ score_max: scoreMax === "2" ? null : "2" })}>1 to 2 stars</Button>
          {topic ? <Button variant="accent" size="sm" onClick={() => set({ topic: null })}>Topic {topic} (clear)</Button> : null}
          {can("data:export") ? <Button variant="ghost" size="sm" className="ml-auto" onClick={downloadReviews}><Download /> Export CSV</Button> : null}
        </div>
        <div aria-live="polite">
          {q.trim().length < 2 ? (
            <EmptyState as="h2" icon={<Search aria-hidden="true" />} title="Search the reviews">
              Type at least two characters, or try one of these:{" "}
              {EXAMPLES.map((e) => (
                <button key={e} type="button" className="mx-1 font-semibold text-accent underline" onClick={() => { setDraft(e); set({ q: e }); }}>{e}</button>
              ))}
            </EmptyState>
          ) : search.isPending ? (
            <div className="grid gap-2" role="status" aria-label="Searching"><Skeleton className="h-24 w-full" /><Skeleton className="h-24 w-full" /><Skeleton className="h-24 w-full" /></div>
          ) : search.isError ? (
            <p role="alert" className="text-danger">The search failed. {search.error.message} <button type="button" className="font-semibold underline" onClick={() => search.refetch()}>Try again</button></p>
          ) : (
            <>
              <p className="mb-2 text-sm text-muted-foreground" data-testid="search-summary">
                {formatNumber(search.data.total)} reviews found
                {search.data.mode_used !== search.data.mode_requested ? `. Showing keyword results because ${search.data.degraded_reason?.toLowerCase() ?? "the requested mode is unavailable"}` : ` (${search.data.mode_used} search)`}.
              </p>
              {search.data.results.length === 0 ? (
                <EmptyState as="h2" title="No reviews match">Try fewer words, another sentiment, or a wider date range.</EmptyState>
              ) : (
                <ul className="grid gap-2" aria-label="Search results">
                  {search.data.results.map((r) => <ReviewCard key={r.id} review={r} />)}
                </ul>
              )}
              <div className="mt-3 flex items-center justify-end gap-2">
                <span className="text-sm text-muted-foreground">Page {search.data.page}</span>
                <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => set({ page: String(page - 1) })}>Previous</Button>
                <Button variant="outline" size="sm" disabled={!search.data.has_more} onClick={() => set({ page: String(page + 1) })}>Next</Button>
              </div>
            </>
          )}
        </div>
      </section>
      <ChartCard
        title="Sentiment over time"
        description="Share of positive and negative reviews, and the average score."
        query={trend}
        isEmpty={(d) => d.points.every((p) => !p.reviews)}
        build={sentimentTrendOption}
        label={(d) => `Line chart of review sentiment by ${d.grain}, ${d.points.length} points`}
        csv={(d) => ({ columns: ["period", "reviews", "avg_score", "positive_share", "negative_share"], rows: d.points.map((p) => ({ ...p })) })}
        height={300}
      />
      <div className="grid gap-4 xl:grid-cols-2">
        <ChartCard
          title="What reviews talk about"
          description="The biggest topics. Red bars are mostly negative. Click a topic to read examples."
          query={topics}
          isEmpty={(d) => d.topics.length === 0}
          emptyText="No topics have been computed for this data yet."
          build={topicBarOption}
          label={(d) => `Bar chart of ${d.topics.length} review topics; the biggest has ${formatNumber(d.topics[0]?.reviews)} reviews`}
          csv={(d) => ({ columns: ["topic_id", "label", "keywords", "reviews", "share", "avg_score", "negative_share"], rows: d.topics.map((t) => ({ ...t, keywords: t.keywords.join(" ") })) })}
          onEvents={{
            click: (p) => {
              const index = (p as { dataIndex?: number }).dataIndex;
              const t = topics.data?.topics[index ?? -1];
              if (t) { const words = t.keywords.slice(0, 3).join(" ") || (t.label ?? ""); setDraft(words); set({ q: words, mode: "keyword", topic: String(t.topic_id) }); }
            },
          }}
          height={380}
          footer={
            topics.data?.topics.length ? (
              <ul className="flex flex-wrap gap-2" aria-label="Topics">
                {topics.data.topics.slice(0, 12).map((t) => (
                  <li key={t.topic_id}>
                    <Button variant="outline" size="sm" onClick={() => { const words = t.keywords.slice(0, 3).join(" ") || (t.label ?? ""); setDraft(words); set({ q: words, mode: "keyword", topic: String(t.topic_id) }); }}>
                      {t.label ?? `Topic ${t.topic_id}`} ({formatPercent(t.share, 0)})
                    </Button>
                  </li>
                ))}
              </ul>
            ) : undefined
          }
        />
        <ChartCard
          title="Score distribution"
          description={scores.data ? `Average ${scores.data.average?.toFixed(2) ?? "n/a"} of 5 over ${formatNumber(scores.data.total)} written reviews.` : "Written reviews by star rating."}
          query={scores}
          isEmpty={(d) => d.total === 0}
          build={(d, t) => scoreDistributionOption(d.counts, t)}
          label={(d) => `Bar chart of ${formatNumber(d.total)} reviews by star rating`}
          csv={(d) => ({ columns: ["stars", "reviews"], rows: d.counts.map((n, i) => ({ stars: i + 1, reviews: n })) })}
          height={380}
        />
      </div>
    </>
  );
}

async function fetchCsv(api: <T>(path: string, init?: RequestInit) => Promise<T>, path: string): Promise<Blob | null> {
  try {
    const text = await api<string>(path);
    return new Blob([text], { type: "text/csv;charset=utf-8" });
  } catch {
    return null;
  }
}

export default function Reviews() {
  return (
    <RequirePermission permission="reviews:search" what="Review search">
      <ReviewsInner />
    </RequirePermission>
  );
}
