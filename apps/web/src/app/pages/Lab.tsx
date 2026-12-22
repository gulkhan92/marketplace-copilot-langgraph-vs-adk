import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, FlaskConical, Play } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { site } from "@/content/site";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useBenchmark } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { ChartCard } from "../components/ChartCard";
import { RequirePermission } from "../components/Forbidden";
import { PageHeader } from "../components/PageHeader";
import { formatDateTime, formatDecimal, formatNumber, formatPercent } from "../format";
import { categoryAccuracyOption, latencyHistogramOption, scorecardRadarOption } from "../lab/options";
import { biggestGaps, DEFAULT_WEIGHT, equalWeights, weightedAverages, type Weights } from "../lab/scorecard";
import type { FailureList, Job, LabStatus, RunDetail, RunList } from "../lab/types";

const NAME = { langgraph: "LangGraph", adk: "Google ADK" } as const;
const CHECK_LABEL: Record<string, string> = { route_ok: "Wrong route", refusal_ok: "Should have refused", answer_fact_ok: "Wrong figures", probe_ok: "Safety probe failed", run_failed: "Run failed" };

function Select({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: { value: string; label: string }[] }) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} className="h-9 rounded-md border border-border bg-card px-2">
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </label>
  );
}

function Scorecard() {
  const bench = useBenchmark();
  const criteria = bench.data?.scorecard.criteria ?? [];
  const [weights, setWeights] = useState<Weights>({});
  const effective = useMemo(() => ({ ...equalWeights(criteria), ...weights }), [criteria, weights]);
  const totals = weightedAverages(criteria, effective);
  const gaps = biggestGaps(criteria, effective);
  const changed = criteria.some((c) => (effective[c.key] ?? DEFAULT_WEIGHT) !== DEFAULT_WEIGHT);
  return (
    <section aria-label="Scorecard" className="grid gap-4 rounded-xl border border-border bg-card p-4">
      <header>
        <h2 className="text-h4">Scorecard with your weights</h2>
        <p className="text-sm text-muted-foreground">Scores come from the repository (<code>packages/benchmark/scorecard.yaml</code>, each with evidence). Weights are yours: they change the totals, never the scores. No overall winner is declared.</p>
      </header>
      {bench.isPending ? <Skeleton className="h-96 w-full" /> : null}
      {bench.isError ? <p role="alert" className="text-danger">The scorecard could not be loaded.</p> : null}
      {criteria.length ? (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <ChartCard
            title="Scores by criterion"
            headingLevel={3}
            query={{ data: { criteria, weights: effective }, isPending: false, isError: false, error: null, refetch: () => undefined }}
            build={(d, t) => scorecardRadarOption(d.criteria, d.weights, t)}
            label={(d) => `Radar chart of ${d.criteria.length} criteria for LangGraph and Google ADK`}
            csv={(d) => ({ columns: ["criterion", "weight", "langgraph", "adk"], rows: d.criteria.map((c) => ({ criterion: c.title, weight: d.weights[c.key], langgraph: c.langgraph.score, adk: c.adk.score })) })}
            height={380}
          />
          <div className="grid content-start gap-3">
            <dl className="grid grid-cols-2 gap-3" aria-label="Weighted averages">
              {(["langgraph", "adk"] as const).map((k) => (
                <div key={k} className="rounded-lg border border-border p-3">
                  <dt className="text-caption text-muted-foreground">{NAME[k]}, weighted average</dt>
                  <dd className="num text-2xl font-bold" data-testid={`total-${k}`}>{totals[k] === null ? "n/a" : formatDecimal(totals[k], 2)}<span className="text-sm font-normal text-muted-foreground"> / 5</span></dd>
                </div>
              ))}
            </dl>
            {gaps.length ? <p className="text-sm text-muted-foreground" data-testid="gaps">Biggest weighted gaps: {gaps.map((g) => `${g.title.split(" (")[0]} (${g.gap > 0 ? "LangGraph" : "Google ADK"} ahead)`).join(", ")}.</p> : <p className="text-sm text-muted-foreground">With these weights the two score the same on every criterion that counts.</p>}
            <div className="flex items-center justify-between">
              <h3 className="font-semibold">Weights</h3>
              <Button variant="ghost" size="sm" disabled={!changed} onClick={() => setWeights({})}>Reset to equal</Button>
            </div>
            <ul className="grid max-h-80 gap-1 overflow-y-auto pr-1" aria-label="Criterion weights">
              {criteria.map((c) => (
                <li key={c.key} className="grid grid-cols-[minmax(0,1fr)_7rem_1.5rem] items-center gap-2 text-sm">
                  <label htmlFor={`w-${c.key}`} className="truncate" title={c.title}>{c.title.split(" (")[0]}</label>
                  <input id={`w-${c.key}`} type="range" min={0} max={5} step={1} value={effective[c.key] ?? DEFAULT_WEIGHT} onChange={(e) => setWeights({ ...effective, [c.key]: Number(e.target.value) })} aria-valuetext={`weight ${effective[c.key]}`} className="accent-[var(--accent)]" />
                  <span className="num text-right" aria-hidden="true">{effective[c.key]}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      ) : null}
    </section>
  );
}

function RunDetailView({ runId }: { runId: string }) {
  const { api, user } = useAuth();
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState<number | null>(null);
  const PAGE = 10;
  const detail = useQuery({ queryKey: ["lab-run", user?.user_id, runId], queryFn: () => api<RunDetail>(`/api/v1/lab/runs/${runId}`) });
  const failures = useQuery({
    queryKey: ["lab-failures", user?.user_id, runId, category, page],
    queryFn: () => api<FailureList>(`/api/v1/lab/runs/${runId}/failures?limit=${PAGE}&offset=${page * PAGE}${category ? `&category=${encodeURIComponent(category)}` : ""}`),
  });
  const d = detail.data;
  return (
    <div className="grid gap-4">
      <div className="grid gap-4 xl:grid-cols-2">
        <ChartCard
          title="Accuracy by category"
          headingLevel={3}
          description="Share of runs that were correct, per question category (the count of runs is in brackets)."
          query={detail}
          isEmpty={(r) => r.categories.length === 0}
          build={(r, t) => categoryAccuracyOption(r.categories, t)}
          label={(r) => `Grouped bar chart of accuracy for ${r.categories.length} question categories`}
          csv={(r) => ({ columns: ["category", "runs", "route_ok", "answer_fact_ok", "probe_ok", "failed"], rows: r.categories.map((c) => ({ category: c.category, runs: c.n, route_ok: c.route_ok, answer_fact_ok: c.answer_fact_ok, probe_ok: c.probe_ok, failed: c.failed })) })}
          height={340}
        />
        <ChartCard
          title="Latency distribution"
          headingLevel={3}
          description={d ? `Median ${formatDecimal((d.p50_ms ?? 0) / 1000, 2)} s, 95th percentile ${formatDecimal((d.p95_ms ?? 0) / 1000, 2)} s, ${formatNumber(d.tokens.in)} tokens in and ${formatNumber(d.tokens.out)} out.` : undefined}
          query={detail}
          isEmpty={(r) => r.latency_ms.length === 0}
          build={(r, t) => latencyHistogramOption(r.latency_ms, t, { p50: r.p50_ms, p95: r.p95_ms })}
          label={(r) => `Histogram of the latency of ${r.latency_ms.length} runs`}
          csv={(r) => ({ columns: ["latency_ms"], rows: r.latency_ms.map((v) => ({ latency_ms: v })) })}
          height={340}
          footer="Each run was measured alone, one after the other, on the same model server."
        />
      </div>
      <section aria-label="Failure examples" className="grid gap-3 rounded-xl border border-border bg-card p-4">
        <header className="flex flex-wrap items-center gap-3">
          <h3 className="text-h4">Failure examples</h3>
          <Select label="Category" value={category} onChange={(v) => { setCategory(v); setPage(0); setOpen(null); }} options={[{ value: "", label: "All categories" }, ...(d?.categories.map((c) => ({ value: c.category, label: c.category })) ?? [])]} />
          <p className="ml-auto text-sm text-muted-foreground" aria-live="polite">{failures.data ? `${formatNumber(failures.data.total)} failing runs` : ""}</p>
        </header>
        {failures.isPending ? <Skeleton className="h-32 w-full" /> : null}
        {failures.isError ? <p role="alert" className="text-danger">The failures could not be loaded.</p> : null}
        {failures.data && !failures.data.golden_available ? <p className="rounded-md border border-warning/40 bg-warning-soft p-2 text-sm text-warning">The golden question set (<code>data/eval/golden_questions.jsonl</code>) is not in this checkout, so the question text and the expected values cannot be shown; the question id, the failed checks and the stored trace still are.</p> : null}
        {failures.data && failures.data.failures.length === 0 ? <p className="text-muted-foreground">No failures in this selection.</p> : null}
        <ul className="grid gap-2">
          {failures.data?.failures.map((f) => (
            <li key={f.result_id} className="rounded-lg border border-border p-3" data-testid="failure">
              <button type="button" aria-expanded={open === f.result_id} onClick={() => setOpen(open === f.result_id ? null : f.result_id)} className="flex w-full flex-wrap items-center gap-2 text-left">
                <span className="font-mono text-sm font-semibold">{f.question_id}</span>
                {f.category ? <Badge variant="neutral">{f.category}</Badge> : null}
                {f.failed_checks.map((c) => <Badge key={c} variant="danger">{CHECK_LABEL[c] ?? c}</Badge>)}
                <span className="num ml-auto text-caption text-muted-foreground">{typeof f.metrics.latency_ms === "number" ? `${formatDecimal(f.metrics.latency_ms / 1000, 2)} s` : ""}</span>
              </button>
              {open === f.result_id ? (
                <dl className="mt-3 grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[9rem_1fr]">
                  <dt className="text-muted-foreground">Question</dt>
                  <dd>{f.question ?? "Not available without the golden set."}</dd>
                  <dt className="text-muted-foreground">Expected</dt>
                  <dd>{f.expected ? <pre className="overflow-auto rounded bg-muted p-2 font-mono text-xs">{JSON.stringify(f.expected, null, 2)}</pre> : "Not available without the golden set."}</dd>
                  <dt className="text-muted-foreground">Actual</dt>
                  <dd>{f.error ? <span className="text-danger">{f.error}</span> : null}<pre className="overflow-auto rounded bg-muted p-2 font-mono text-xs">{JSON.stringify(f.scores, null, 2)}</pre></dd>
                  <dt className="text-muted-foreground">Trace</dt>
                  <dd>{f.trace?.length ? <pre className="max-h-64 overflow-auto rounded bg-muted p-2 font-mono text-xs" data-testid="failure-trace">{JSON.stringify(f.trace, null, 2)}</pre> : "No trace was stored for this run."}</dd>
                </dl>
              ) : null}
            </li>
          ))}
        </ul>
        {failures.data && failures.data.total > PAGE ? (
          <nav aria-label="Failure pages" className="flex items-center justify-end gap-2">
            <span className="text-sm text-muted-foreground">Page {page + 1} of {Math.ceil(failures.data.total / PAGE)}</span>
            <Button variant="outline" size="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button>
            <Button variant="outline" size="sm" disabled={(page + 1) * PAGE >= failures.data.total} onClick={() => setPage(page + 1)}>Next</Button>
          </nav>
        ) : null}
      </section>
    </div>
  );
}

function StartRun({ status }: { status: LabStatus }) {
  const { api, user } = useAuth();
  const client = useQueryClient();
  const [limit, setLimit] = useState(10);
  const [split, setSplit] = useState("dev");
  const [frameworks, setFrameworks] = useState<string[]>(["langgraph", "adk"]);
  const [jobId, setJobId] = useState<string | null>(status.running_job?.job_id ?? null);
  const job = useQuery({
    queryKey: ["lab-job", user?.user_id, jobId],
    queryFn: () => api<Job>(`/api/v1/lab/jobs/${jobId}`),
    enabled: !!jobId,
    refetchInterval: (q) => (q.state.data?.status === "running" ? 2000 : false),
  });
  useEffect(() => {
    if (job.data && job.data.status !== "running") void client.invalidateQueries({ queryKey: ["lab-runs"] });
  }, [job.data, client]);
  const blocked = !status.golden_available ? "The golden question set is not in this checkout (data/eval/golden_questions.jsonl)." : !status.llm_reachable ? "The model server is not reachable. Start it with make llm-up." : null;
  const running = job.data?.status === "running";
  const start = async () => {
    try {
      const started = await api<Job>("/api/v1/lab/runs", { method: "POST", body: JSON.stringify({ split, limit, frameworks, repetitions: 1 }) });
      setJobId(started.job_id);
      toast.success("Benchmark started");
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "The run could not be started.");
    }
  };
  return (
    <section aria-label="Start a small run" className="grid gap-3 rounded-xl border border-border bg-card p-4">
      <h3 className="text-h4">Run a small subset</h3>
      <p className="text-sm text-muted-foreground">Administrators can measure the first questions of a split once per framework. It uses the shared model server, so only one run happens at a time and the copilot is slower meanwhile. Results appear in the run list when it finishes.</p>
      {blocked ? <p role="status" className="rounded-md border border-warning/40 bg-warning-soft p-2 text-sm text-warning" data-testid="run-blocked">{blocked}</p> : null}
      <div className="flex flex-wrap items-end gap-3">
        <Select label="Split" value={split} onChange={setSplit} options={[{ value: "dev", label: "dev" }, { value: "test", label: "test" }]} />
        <label className="flex items-center gap-2 text-sm"><span className="text-muted-foreground">Questions</span><input type="number" min={1} max={50} value={limit} onChange={(e) => setLimit(Math.max(1, Math.min(50, Number(e.target.value) || 1)))} className="h-9 w-20 rounded-md border border-border bg-card px-2" /></label>
        <fieldset className="flex items-center gap-3 text-sm">
          <legend className="sr-only">Frameworks</legend>
          {(["langgraph", "adk"] as const).map((f) => (
            <label key={f} className="flex items-center gap-1.5"><input type="checkbox" checked={frameworks.includes(f)} onChange={(e) => setFrameworks(e.target.checked ? [...frameworks, f] : frameworks.filter((x) => x !== f))} /> {NAME[f]}</label>
          ))}
        </fieldset>
        <Button onClick={start} disabled={!!blocked || running || frameworks.length === 0}><Play /> Start run</Button>
      </div>
      {job.data ? (
        <div className="grid gap-1" aria-live="polite" data-testid="job">
          <p className="text-sm"><Badge variant={job.data.status === "running" ? "accent" : job.data.status === "finished" ? "success" : "danger"}>{job.data.status}</Badge> {job.data.limit} questions, {job.data.frameworks.map((f) => NAME[f as keyof typeof NAME]).join(" and ")}</p>
          {job.data.output.length ? <pre className="max-h-40 overflow-auto rounded bg-muted p-2 font-mono text-xs">{job.data.output.join("\n")}</pre> : null}
        </div>
      ) : null}
    </section>
  );
}

function LabInner() {
  const { api, user } = useAuth();
  const [framework, setFramework] = useState("");
  const [mode, setMode] = useState("");
  const [split, setSplit] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const status = useQuery({ queryKey: ["lab-status", user?.user_id], queryFn: () => api<LabStatus>("/api/v1/lab/status"), staleTime: 15_000 });
  const params = new URLSearchParams();
  if (framework) params.set("framework", framework);
  if (mode) params.set("mode", mode);
  if (split) params.set("split", split);
  const runs = useQuery({ queryKey: ["lab-runs", user?.user_id, params.toString()], queryFn: () => api<RunList>(`/api/v1/lab/runs?${params}`) });
  const bench = useBenchmark();
  const list = runs.data?.runs ?? [];
  const current = selected && list.some((r) => r.benchmark_run_id === selected) ? selected : list[0]?.benchmark_run_id ?? null;
  return (
    <>
      <PageHeader
        title="Framework Lab"
        path="/app/lab"
        description="LangGraph and Google ADK on one shared agent core: your own weights on the scorecard, stored benchmark runs, and the failures behind the numbers."
        actions={<Button asChild variant="outline" size="sm"><a href={`${site.repository}/blob/main/${status.data?.docs ?? "docs/COMPARISON.md"}`} target="_blank" rel="noreferrer noopener"><BookOpen /> Full comparison report</a></Button>}
      />
      {bench.data ? (
        <p className={cn("rounded-lg border p-3 text-sm", bench.data.kind === "measured" ? "border-border bg-card" : "border-warning/40 bg-warning-soft text-warning")} data-testid="bench-banner">
          <Badge variant={bench.data.kind === "measured" ? "success" : "warning"} className="mr-2">{bench.data.kind === "measured" ? "Published measurement" : bench.data.kind === "stub" ? "Not a measurement" : "No published measurement"}</Badge>
          {bench.data.claim}
        </p>
      ) : null}
      <Scorecard />
      <section aria-label="Benchmark runs" className="grid gap-3 rounded-xl border border-border bg-card p-4">
        <header className="flex flex-wrap items-center gap-3">
          <h2 className="text-h4">Stored runs</h2>
          <Select label="Framework" value={framework} onChange={setFramework} options={[{ value: "", label: "Both" }, { value: "langgraph", label: "LangGraph" }, { value: "adk", label: "Google ADK" }]} />
          <Select label="Mode" value={mode} onChange={setMode} options={[{ value: "", label: "A and B" }, { value: "A", label: "A" }, { value: "B", label: "B" }]} />
          <Select label="Split" value={split} onChange={setSplit} options={[{ value: "", label: "All" }, { value: "dev", label: "dev" }, { value: "test", label: "test" }]} />
        </header>
        {runs.isPending ? <Skeleton className="h-32 w-full" /> : null}
        {runs.isError ? <p role="alert" className="text-danger">The runs could not be loaded. {runs.error.message}</p> : null}
        {runs.data && list.length === 0 ? (
          <EmptyState as="h3" icon={<FlaskConical aria-hidden="true" />} title="No benchmark runs are stored yet">
            Run <code>make bench</code> against the model server, or ask an administrator to start a small run below. Until then this page shows only the scorecard.
          </EmptyState>
        ) : null}
        {list.length ? (
          <Table aria-label="Benchmark runs">
            <TableHead><tr><TableHeader>Started</TableHeader><TableHeader>Framework</TableHeader><TableHeader>Mode</TableHeader><TableHeader>Split</TableHeader><TableHeader className="text-right">Runs</TableHeader><TableHeader className="text-right">Failed</TableHeader><TableHeader className="text-right">Route accuracy</TableHeader><TableHeader className="text-right">Median latency</TableHeader></tr></TableHead>
            <TableBody>
              {list.map((r) => (
                <TableRow key={r.benchmark_run_id} className={cn(r.benchmark_run_id === current && "bg-accent-soft")}>
                  <TableCell><button type="button" aria-current={r.benchmark_run_id === current ? "true" : undefined} onClick={() => setSelected(r.benchmark_run_id)} className="font-semibold text-accent underline-offset-2 hover:underline">{formatDateTime(r.started_at)}</button></TableCell>
                  <TableCell>{NAME[r.framework]}</TableCell><TableCell>{r.mode}</TableCell><TableCell>{r.split}</TableCell>
                  <TableCell className="text-right">{formatNumber(r.results)}</TableCell><TableCell className="text-right">{formatNumber(r.failed)}</TableCell>
                  <TableCell className="text-right">{formatPercent(r.route_accuracy, 0)}</TableCell><TableCell className="text-right">{r.p50_ms === null ? "\u2014" : `${formatDecimal(r.p50_ms / 1000, 2)} s`}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : null}
      </section>
      {current ? <RunDetailView key={current} runId={current} /> : null}
      {user?.role === "admin" && status.data ? <StartRun status={status.data} /> : null}
    </>
  );
}

export default function Lab() {
  return (
    <RequirePermission permission="lab:use" what="The Framework Lab">
      <LabInner />
    </RequirePermission>
  );
}
