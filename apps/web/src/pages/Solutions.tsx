import { ArrowRight } from "lucide-react";
import { Link } from "react-router";
import { CtaBand, PageHero } from "@/components/site/Sections";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { solutions } from "@/content/solutions";
import { Seo } from "@/lib/seo";

export default function Solutions() {
  return (
    <>
      <Seo title="Solutions" path="/solutions" description="Revenue analytics, delivery performance, customer voice, seller performance, an AI copilot and forecasting on one platform." />
      <PageHero crumbs={[{ label: "Home", href: "/" }, { label: "Solutions" }]} eyebrow="Solutions" title="Six solutions on one platform">
        Each one is built from the same metric catalogue, the same access rules and the same verified answers.
      </PageHero>
      <section className="section-y">
        <ul className="container-page grid gap-6 md:grid-cols-2 lg:grid-cols-3">
          {solutions.map((s) => (
            <li key={s.slug}>
              <Card className="relative h-full transition-shadow hover:shadow-elev-2">
                <CardHeader>
                  <s.icon aria-hidden="true" className="size-8 text-accent" />
                  <CardTitle as="h2">
                    <Link to={`/solutions/${s.slug}`} className="after:absolute after:inset-0 hover:underline">
                      {s.title}
                    </Link>
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <CardDescription>{s.blurb}</CardDescription>
                  <p className="mt-4 inline-flex items-center gap-1 font-semibold text-accent">
                    Learn more <ArrowRight aria-hidden="true" className="size-4" />
                  </p>
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      </section>
      <CtaBand />
    </>
  );
}
