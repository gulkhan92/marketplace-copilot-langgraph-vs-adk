import { ArchitectureDiagram } from "@/components/site/ArchitectureDiagram";
import { CtaBand, Illustration, PageHero, SectionHeading } from "@/components/site/Sections";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Seo } from "@/lib/seo";

const roles = [
  ["Input guard", "Code", "Refuses injection, secret requests, role escalation, database commands, customer personal data and administration data before any model sees the text."],
  ["Supervisor", "Model", "Plans the question: answer, clarify or refuse, a rephrased query, slots and one to three tasks. Invalid output is repaired twice, then a fallback router plans."],
  ["Analytics worker", "Model and code", "Writes a metric specification that compiles to parameterized SQL. Free-form SQL is a guarded fallback."],
  ["Reviews worker", "Model and code", "Hybrid search over Portuguese reviews, topics and statistics, then a summary that cites only retrieved reviews. It has no SQL tool."],
  ["Forecast worker", "Code", "Runs the forecast tool and marks the answer indicative."],
  ["Composer and verifier", "Code", "Builds the answer, charts and citations from tool data, and checks that every number and citation matches."],
];

const flow = [
  "The question arrives with the caller's identity from the authenticated session, never from the request body.",
  "The guard checks it. The supervisor plans, and workers run their tools in read-only transactions under least-privilege database roles.",
  "Row Level Security applies to every query, so the scope holds whatever the model produced.",
  "The composer builds the answer from tool results, and the verifier checks it.",
  "The run streams to the client as typed events, and the plan, steps and answer are stored with the trace.",
];

const tech = [
  ["Backend", "Python 3.12, FastAPI, SQLAlchemy, Pydantic"],
  ["Data", "PostgreSQL 17 with pgvector, a typed star schema and analytics views"],
  ["Agents", "LangGraph 1.2 and Google ADK 2.16 on one shared core"],
  ["Model", "A local model through an OpenAI-compatible server, default Qwen3.5-2B 4-bit"],
  ["Retrieval", "BAAI/bge-m3 embeddings, HNSW index, Portuguese full-text search, reciprocal rank fusion"],
  ["Frontend", "React 19, TypeScript, Vite, TanStack Query, Tailwind CSS, Radix UI"],
];

export default function Platform() {
  return (
    <>
      <Seo title="Platform" path="/platform" description="Architecture of the platform: a supervisor, three workers, a composer and a verifier, running on a local model." />
      <PageHero crumbs={[{ label: "Home", href: "/" }, { label: "Platform" }]} eyebrow="Platform" title="How the platform works">
        A language model plans and proposes. Code compiles queries, enforces access and verifies what comes back.
      </PageHero>
      <section className="section-y">
        <div className="container-page">
          <SectionHeading title="Architecture" />
          <div className="mt-8 rounded-xl border border-border bg-card p-4 shadow-elev-1 sm:p-8">
            <ArchitectureDiagram className="h-auto w-full" />
          </div>
        </div>
      </section>
      <section className="section-y bg-muted">
        <div className="container-page">
          <SectionHeading title="Agent roles" />
          <div className="mt-8">
            <Table>
              <TableHead>
                <TableRow className="border-t-0">
                  <TableHeader>Role</TableHeader>
                  <TableHeader>Implemented as</TableHeader>
                  <TableHeader>What it does</TableHeader>
                </TableRow>
              </TableHead>
              <TableBody>
                {roles.map(([a, b, c]) => (
                  <TableRow key={a}>
                    <TableCell className="font-semibold">{a}</TableCell>
                    <TableCell>{b}</TableCell>
                    <TableCell className="min-w-72 font-normal">{c}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </div>
      </section>
      <section className="section-y">
        <div className="container-page grid gap-12 lg:grid-cols-12">
          <div className="lg:col-span-6">
            <SectionHeading title="Data flow" />
            <ol className="mt-6 grid gap-4">
              {flow.map((step, i) => (
                <li key={step} className="flex gap-4">
                  <span className="num grid size-8 shrink-0 place-items-center rounded-full bg-accent-soft font-semibold text-accent-soft-foreground">{i + 1}</span>
                  <span>{step}</span>
                </li>
              ))}
            </ol>
          </div>
          <div className="lg:col-span-6">
            <Illustration src="/images/team-collaboration.svg" alt="Illustration of a planning board with cards in three columns" />
          </div>
        </div>
      </section>
      <section className="section-y bg-muted">
        <div className="container-page">
          <SectionHeading title="Local first">
            The copilot is built for a model server on the same machine, reached through an OpenAI-compatible endpoint, so questions and
            data do not leave it. Nothing in the repository calls a hosted model API. A small model gets small tasks, structured output
            with repair, and a verifier, which is why those are code and not prompts.
          </SectionHeading>
          <dl className="mt-10 grid gap-x-8 gap-y-5 md:grid-cols-2">
            {tech.map(([k, v]) => (
              <div key={k} className="border-t border-border pt-4">
                <dt className="font-semibold">{k}</dt>
                <dd className="text-muted-foreground">{v}</dd>
              </div>
            ))}
          </dl>
        </div>
      </section>
      <CtaBand />
    </>
  );
}
