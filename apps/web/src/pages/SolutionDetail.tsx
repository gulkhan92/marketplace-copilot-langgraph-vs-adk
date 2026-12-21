import { Check } from "lucide-react";
import { Link, useParams } from "react-router";
import { CtaBand, Illustration, PageHero, SectionHeading } from "@/components/site/Sections";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { relatedArticles } from "@/content/articles";
import { solutionBySlug } from "@/content/solutions";
import { Seo } from "@/lib/seo";
import NotFound from "./NotFound";

export default function SolutionDetail() {
  const { slug = "" } = useParams();
  const solution = solutionBySlug(slug);
  if (!solution) return <NotFound />;
  const related = relatedArticles(solution.related);
  return (
    <>
      <Seo title={solution.title} path={`/solutions/${solution.slug}`} description={solution.blurb} />
      <PageHero
        crumbs={[{ label: "Home", href: "/" }, { label: "Solutions", href: "/solutions" }, { label: solution.title }]}
        eyebrow="Solution"
        title={solution.title}
        aside={<Illustration src={solution.image} alt={solution.imageAlt} priority />}
      >
        {solution.blurb}
      </PageHero>
      <section className="section-y">
        <div className="container-page grid gap-12 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <SectionHeading title="The problem" />
            <p className="mt-4 text-body-lg text-muted-foreground">{solution.problem}</p>
          </div>
          <div className="lg:col-span-7">
            <h2 className="text-h3">Capabilities</h2>
            <ul className="mt-5 grid gap-4">
              {solution.capabilities.map((c) => (
                <li key={c} className="flex gap-3">
                  <Check aria-hidden="true" className="mt-1 size-5 shrink-0 text-success" />
                  <span>{c}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>
      {related.length > 0 ? (
        <section className="section-y bg-muted">
          <div className="container-page">
            <h2 className="text-h3">Related articles</h2>
            <ul className="mt-6 grid gap-6 md:grid-cols-2">
              {related.map((a) => (
                <li key={a.slug}>
                  <Card className="relative h-full">
                    <CardHeader>
                      <CardTitle>
                        <Link to={`/resources/${a.slug}`} className="after:absolute after:inset-0 hover:underline">
                          {a.title}
                        </Link>
                      </CardTitle>
                    </CardHeader>
                    <CardContent>
                      <CardDescription>{a.description}</CardDescription>
                    </CardContent>
                  </Card>
                </li>
              ))}
            </ul>
          </div>
        </section>
      ) : null}
      <CtaBand />
    </>
  );
}
