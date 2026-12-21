import { ExternalLink } from "lucide-react";
import { ChartSkeleton } from "@/components/charts/ChartSkeleton";
import { LazyChart } from "@/components/charts/LazyChart";
import { dependencyOption, latencyOption, locOption, qualityOption, radarOption } from "@/components/charts/options";
import { PageHero, SectionHeading } from "@/components/site/Sections";
import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { site } from "@/content/site";
import { formatLongDate } from "@/lib/format";
import { useBenchmark, type Benchmark } from "@/lib/queries";
import { Seo } from "@/lib/seo";

const docs = (name: string) => `${site.repository}/blob/main/docs/${name}`;

function Banner({ data }: { data: Benchmark }) {
  if (data.kind === "measured") {
    return (
      <p className="rounded-lg border border-border bg-card p-4">
        <Badge variant="success" className="mr-2">Measured</Badge>
        Model {data.model}, {data.questions} questions, {data.repetitions} repetitions per cell. {data.claim}
      </p>
    );
  }
  return (
    <p className="rounded-lg border border-warning/40 bg-warning-soft p-4 text-warning">
      <Badge variant="warning" className="mr-2">{data.kind === "stub" ? "Not a measurement" : "No measurements yet"}</Badge>
      {data.kind === "stub"
        ? "The figures come from a scripted stand-in model and check the harness only."
        : "The benchmark has not been run against a model server yet, so no quality, reliability or latency figures are published. The charts below are the scorecard and the footprint, which are computed from the repository."}
    </p>
  );
}

export default function FrameworkLab() {
  const { data, isPending, isError } = useBenchmark();
  const measured = data?.kind === "measured";
  const quality = measured && data.cells ? qualityOption(data.cells) : null;
  const latency = measured && data.cells ? latencyOption(data.cells) : null;
  return (
    <>
      <Seo title="Framework Lab" path="/framework-lab" description="LangGraph and Google ADK compared on one shared agent core: scorecard, footprint and, once run, measured quality and latency." />
      <PageHero crumbs={[{ label: "Home", href: "/" }, { label: "Framework Lab" }]} eyebrow="Framework Lab" title="LangGraph and Google ADK, compared on one core">
        A public, read-only summary of the benchmark. It does not name an overall winner: the right choice depends on what a team weighs.
      </PageHero>
      <section className="section-y">
        <div className="container-page grid gap-12">
          {isPending ? <ChartSkeleton height={380} /> : null}
          {isError ? (
            <EmptyState title="The benchmark summary is unavailable">It could not be loaded. Try again later, or read the full report in the repository.</EmptyState>
          ) : null}
          {data ? (
            <>
              <Banner data={data} />
              <div>
                <SectionHeading as="h2" title="Qualitative scorecard">
                  Scores from 1 to 5 for this project's needs, each with a written justification and evidence in the repository. They are the
                  author's assessment, not measurements.
                </SectionHeading>
                <div className="mt-8 grid items-start gap-8 lg:grid-cols-12">
                  <div className="rounded-xl border border-border bg-card p-4 shadow-elev-1 lg:col-span-7">
                    <LazyChart option={radarOption(data.scorecard)} height={420} label="Radar chart of the qualitative scorecard, LangGraph and Google ADK" />
                  </div>
                  <div className="lg:col-span-5">
                    <Table>
                      <TableHead>
                        <TableRow className="border-t-0">
                          <TableHeader>Criterion</TableHeader>
                          <TableHeader>LangGraph</TableHeader>
                          <TableHeader>ADK</TableHeader>
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {data.scorecard.criteria.map((c) => (
                          <TableRow key={c.key}>
                            <TableCell className="font-normal">{c.title.split(" (")[0]}</TableCell>
                            <TableCell>{c.langgraph.score}</TableCell>
                            <TableCell>{c.adk.score}</TableCell>
                          </TableRow>
                        ))}
                        <TableRow>
                          <TableCell className="font-semibold">Weighted average</TableCell>
                          <TableCell className="font-semibold">{data.scorecard.weighted_average.langgraph}</TableCell>
                          <TableCell className="font-semibold">{data.scorecard.weighted_average.adk}</TableCell>
                        </TableRow>
                      </TableBody>
                    </Table>
                    <p className="mt-3 text-caption text-muted-foreground">
                      Weights are equal by default and editable in the repository, so the average states no preference.
                    </p>
                  </div>
                </div>
              </div>
              <div>
                <SectionHeading title="Engineering footprint">Computed from the repository and the installed environment.</SectionHeading>
                <div className="mt-8 grid gap-8 md:grid-cols-2">
                  <div className="rounded-xl border border-border bg-card p-4 shadow-elev-1">
                    <LazyChart option={locOption(data.footprint)} height={200} label="Bar chart of adapter lines of code for LangGraph and Google ADK" />
                  </div>
                  <div className="rounded-xl border border-border bg-card p-4 shadow-elev-1">
                    <LazyChart option={dependencyOption(data.footprint)} height={200} label="Bar chart of installed size of the dependencies added beyond the shared core" />
                  </div>
                </div>
                {data.footprint.adk.dependencies.not_installed.length > 0 ? (
                  <p className="mt-3 text-caption text-muted-foreground">
                    Some optional dependencies were not installed where this was measured, so the sizes are a lower bound.
                  </p>
                ) : null}
              </div>
              {measured ? (
                <div>
                  <SectionHeading title="Measured results">With 95 percent bootstrap intervals over questions. Mode A, temperature 0.</SectionHeading>
                  <div className="mt-8 grid gap-8 md:grid-cols-2">
                    {quality ? (
                      <div className="rounded-xl border border-border bg-card p-4 shadow-elev-1">
                        <LazyChart option={quality} height={380} label="Bar chart of quality metrics for both frameworks" />
                      </div>
                    ) : null}
                    {latency ? (
                      <div className="rounded-xl border border-border bg-card p-4 shadow-elev-1">
                        <LazyChart option={latency} height={380} label="Bar chart of median and 95th percentile latency for both frameworks" />
                      </div>
                    ) : null}
                  </div>
                  {data.differences?.length ? (
                    <ul className="mt-6 list-disc pl-6 text-muted-foreground">
                      {data.differences.map((d) => (
                        <li key={d}>{d}</li>
                      ))}
                    </ul>
                  ) : null}
                </div>
              ) : null}
              <div>
                <SectionHeading title="Limitations">What these results can and cannot say.</SectionHeading>
                <ol className="mt-6 grid list-decimal gap-3 pl-6 text-muted-foreground">
                  {data.limitations.map((l) => (
                    <li key={l}>{l}</li>
                  ))}
                </ol>
              </div>
              <div className="flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-border pt-6 text-sm">
                <span className="text-muted-foreground">Generated {formatLongDate(data.generated_at.slice(0, 10))}.</span>
                {[["Methodology", docs("BENCHMARK.md")], ["Full comparison report", docs("COMPARISON.md")]].map(([label, href]) => (
                  <a key={label} href={href} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 font-semibold text-accent underline underline-offset-4">
                    {label} <ExternalLink aria-hidden="true" className="size-3.5" />
                  </a>
                ))}
              </div>
            </>
          ) : null}
        </div>
      </section>
    </>
  );
}
