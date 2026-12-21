import { CtaBand, Illustration, PageHero, SectionHeading } from "@/components/site/Sections";
import { site } from "@/content/site";
import { Seo } from "@/lib/seo";

export default function About() {
  return (
    <>
      <Seo title="About" path="/about" description="What this open source project is, why it compares LangGraph and Google ADK, and the data it runs on." />
      <PageHero crumbs={[{ label: "Home", href: "/" }, { label: "About" }]} eyebrow="About" title="An open source marketplace intelligence project"
        aside={<Illustration src="/images/region-skyline.svg" alt="Stylized city skyline, an abstract illustration" priority />}>
        {site.name} is the fictional brand of the {site.project}, a demonstration of analytics and an AI copilot for an online marketplace.
      </PageHero>
      <section className="section-y">
        <div className="container-page grid gap-12 lg:grid-cols-12">
          <div className="lg:col-span-6">
            <SectionHeading title="Why it exists" />
            <div className="mt-4 grid gap-4 text-body-lg text-muted-foreground">
              <p>
                Most analytics assistants are demonstrated on a few easy questions. This project asks what it takes to answer marketplace
                questions reliably with a small model running on one machine: compiled metric queries, access enforced by the database,
                answers verified by code, and a benchmark that says what worked.
              </p>
              <p>
                It also builds the copilot twice, on LangGraph and on Google ADK, behind one API and over one shared core, so the two
                frameworks can be compared on the same task without the logic around them getting in the way.
              </p>
            </div>
          </div>
          <div className="lg:col-span-6">
            <SectionHeading title="The data" />
            <div className="mt-4 grid gap-4 text-body-lg text-muted-foreground">
              <p>
                The demonstration runs on the <a className="font-semibold text-accent underline" href={site.dataSource.olistUrl} target="_blank" rel="noreferrer noopener">{site.dataSource.olist}</a>:
                about 100,000 orders from 2016 to 2018 across 27 Brazilian states, with written reviews in Portuguese. The licence is
                non-commercial, and the figures describe that dataset, not a current marketplace.
              </p>
              <p>State boundaries come from IBGE. The brand, the pages and the scenarios are illustrative, and there are no customers, testimonials or named people.</p>
            </div>
          </div>
        </div>
      </section>
      <section className="section-y bg-muted">
        <div className="container-page">
          <SectionHeading title="Open source">
            The code, the documentation, the architecture decisions and the benchmark harness are in the repository. Issues and pull requests are welcome.
          </SectionHeading>
          <p className="mt-6">
            <a className="font-semibold text-accent underline underline-offset-4" href={site.repository} target="_blank" rel="noreferrer noopener">
              {site.repository.replace("https://", "")}
            </a>
          </p>
        </div>
      </section>
      <CtaBand />
    </>
  );
}
