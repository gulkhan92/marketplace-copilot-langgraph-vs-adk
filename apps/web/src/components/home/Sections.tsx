import { ArrowRight, Check } from "lucide-react";
import { Link } from "react-router";
import { ArchitectureDiagram } from "@/components/site/ArchitectureDiagram";
import { SectionHeading } from "@/components/site/Sections";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { LazyChart } from "@/components/charts/LazyChart";
import { ChartSkeleton } from "@/components/charts/ChartSkeleton";
import { radarOption } from "@/components/charts/options";
import { articles } from "@/content/articles";
import { faq } from "@/content/faq";
import { solutions } from "@/content/solutions";
import { useBenchmark } from "@/lib/queries";

export function SolutionsGrid() {
  return (
    <section className="section-y" aria-labelledby="solutions-title">
      <div className="container-page">
        <SectionHeading id="solutions-title" eyebrow="Solutions" title="One platform for the questions a marketplace asks">
          Each solution is a real capability of the repository, from the metric catalogue to the copilot.
        </SectionHeading>
        <ul className="mt-12 grid gap-6 md:grid-cols-2 lg:grid-cols-3">
          {solutions.map((s) => (
            <li key={s.slug}>
              <Card className="h-full transition-shadow hover:shadow-elev-2">
                <CardHeader>
                  <s.icon aria-hidden="true" className="size-8 text-accent" />
                  <CardTitle>
                    <Link to={`/solutions/${s.slug}`} className="after:absolute after:inset-0 relative hover:underline">
                      {s.title}
                    </Link>
                  </CardTitle>
                </CardHeader>
                <CardContent className="relative">
                  <CardDescription>{s.blurb}</CardDescription>
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

export function PlatformSection() {
  return (
    <section className="section-y bg-muted" aria-labelledby="platform-title">
      <div className="container-page">
        <SectionHeading id="platform-title" eyebrow="Platform" title="A supervisor, three workers, and a check on every number">
          The model plans and proposes. Code compiles queries, enforces access and verifies the result.
        </SectionHeading>
        <div className="mt-10 rounded-xl border border-border bg-card p-4 shadow-elev-1 sm:p-8">
          <ArchitectureDiagram className="h-auto w-full" />
        </div>
        <div className="mt-8">
          <Button asChild variant="outline">
            <Link to="/platform">
              How the platform works <ArrowRight aria-hidden="true" />
            </Link>
          </Button>
        </div>
      </div>
    </section>
  );
}

export function LabTeaser() {
  const { data, isPending, isError } = useBenchmark();
  return (
    <section className="section-y" aria-labelledby="lab-title">
      <div className="container-page grid items-center gap-10 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <SectionHeading id="lab-title" eyebrow="Framework Lab" title="LangGraph and Google ADK, side by side">
            The same copilot is built twice on one shared core, so the comparison isolates orchestration. The chart is the qualitative
            scorecard, with evidence for every score.
          </SectionHeading>
          <p className="mt-4 text-sm text-muted-foreground">
            {data?.kind === "measured"
              ? "Measured results are published on the Framework Lab page."
              : "Measured results are not published yet. The Framework Lab page says what has and has not been run."}
          </p>
          <Button asChild className="mt-6">
            <Link to="/framework-lab">
              Open the Framework Lab <ArrowRight aria-hidden="true" />
            </Link>
          </Button>
        </div>
        <div className="lg:col-span-7">
          <div className="rounded-xl border border-border bg-card p-4 shadow-elev-1">
            {isPending ? (
              <ChartSkeleton height={380} />
            ) : isError || !data ? (
              <p role="status" className="grid h-[380px] place-items-center text-muted-foreground">
                The benchmark summary is unavailable.
              </p>
            ) : (
              <LazyChart option={radarOption(data.scorecard)} height={380} label="Radar chart of the qualitative scorecard, LangGraph and Google ADK, 16 criteria scored 1 to 5" />
            )}
          </div>
        </div>
      </div>
    </section>
  );
}

const scenarios = [
  {
    title: "Finding why review scores dropped",
    body: "A category manager asks which topics appear in one and two star reviews for a state. The reviews worker searches the Portuguese text, groups it by topic and cites the reviews it used.",
  },
  {
    title: "A seller checks their own delivery rate",
    body: "A seller asks about their on-time rate. The question runs under Row Level Security, so the answer covers that seller's orders and no one else's, even if the question asks for more.",
  },
  {
    title: "Preparing a quarterly outlook",
    body: "An analyst asks for the revenue forecast for the next three months. The forecast comes with a prediction interval and a note that it is indicative.",
  },
];

export function Scenarios() {
  return (
    <section className="section-y bg-muted" aria-labelledby="scenarios-title">
      <div className="container-page">
        <SectionHeading id="scenarios-title" eyebrow="Scenarios" title="What people ask">
          Three examples of the questions the platform is built for.
        </SectionHeading>
        <ul className="mt-12 grid gap-6 md:grid-cols-3">
          {scenarios.map((s) => (
            <li key={s.title}>
              <Card className="h-full">
                <CardHeader>
                  <Badge variant="accent" className="w-fit">
                    Illustrative scenario
                  </Badge>
                  <CardTitle>{s.title}</CardTitle>
                </CardHeader>
                <CardContent>
                  <p className="text-muted-foreground">{s.body}</p>
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

/** Only controls that exist in the code and are covered by tests (see docs/SECURITY.md). */
export const controls = [
  "Passwords hashed with argon2id, with a constant-time check and the same answer for unknown accounts.",
  "Short-lived access tokens and a rotating refresh token in an httpOnly cookie, with reuse detection.",
  "Four roles with permissions checked on every request, read from the database each time.",
  "PostgreSQL Row Level Security isolating each seller's data, including for the copilot.",
  "An append-only audit log, with client addresses stored only as keyed hashes.",
  "Strict security headers and an explicit CORS allowlist, request size limits and rate limits.",
  "Model output verified by code: numbers must match tool results and citations must be retrieved reviews.",
];

export function SecuritySection() {
  return (
    <section className="section-y" aria-labelledby="security-title">
      <div className="container-page grid gap-10 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <SectionHeading id="security-title" eyebrow="Security and governance" title="Access is enforced where the data lives">
            The list reflects controls that exist in the code and are covered by tests. The platform makes no claim of certification.
          </SectionHeading>
          <Button asChild variant="outline" className="mt-6">
            <Link to="/security">
              Security details <ArrowRight aria-hidden="true" />
            </Link>
          </Button>
        </div>
        <ul className="grid gap-4 lg:col-span-7">
          {controls.map((c) => (
            <li key={c} className="flex gap-3">
              <Check aria-hidden="true" className="mt-1 size-5 shrink-0 text-success" />
              <span>{c}</span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

export function FeaturedArticles() {
  return (
    <section className="section-y bg-muted" aria-labelledby="articles-title">
      <div className="container-page">
        <SectionHeading id="articles-title" eyebrow="Resources" title="Technical notes from the build">
          Findings from building the platform, written for engineers.
        </SectionHeading>
        <ul className="mt-12 grid gap-6 md:grid-cols-2 lg:grid-cols-4">
          {articles.map((a) => (
            <li key={a.slug}>
              <Card className="h-full overflow-hidden">
                <img src={a.cover} alt="" width={1200} height={630} loading="lazy" decoding="async" className="aspect-[1200/630] w-full object-cover" />
                <CardHeader className="pt-5">
                  <CardTitle className="text-base">
                    <Link to={`/resources/${a.slug}`} className="hover:underline">
                      {a.title}
                    </Link>
                  </CardTitle>
                </CardHeader>
                <CardContent className="pt-2">
                  <p className="text-caption text-muted-foreground">{a.minutes} min read</p>
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

export function FaqSection() {
  return (
    <section className="section-y" aria-labelledby="faq-title">
      <div className="container-page grid gap-10 lg:grid-cols-12">
        <div className="lg:col-span-4">
          <SectionHeading id="faq-title" eyebrow="FAQ" title="Questions we expect" />
        </div>
        <div className="lg:col-span-8">
          <Accordion type="single" collapsible>
            {faq.map((item, i) => (
              <AccordionItem key={item.q} value={`faq-${i}`}>
                <AccordionTrigger>{item.q}</AccordionTrigger>
                <AccordionContent>{item.a}</AccordionContent>
              </AccordionItem>
            ))}
          </Accordion>
        </div>
      </div>
    </section>
  );
}
