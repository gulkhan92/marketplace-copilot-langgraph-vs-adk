import { Link } from "react-router";
import { PageHero } from "@/components/site/Sections";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { articles } from "@/content/articles";
import { formatLongDate } from "@/lib/format";
import { Seo } from "@/lib/seo";

export default function Resources() {
  return (
    <>
      <Seo title="Resources" path="/resources" description="Technical articles written from the findings of building the platform." />
      <PageHero crumbs={[{ label: "Home", href: "/" }, { label: "Resources" }]} eyebrow="Resources" title="Technical notes from the build">
        Four articles written from the project's real findings. Where something was not measured, the article says so.
      </PageHero>
      <section className="section-y">
        <ul className="container-page grid gap-6 md:grid-cols-2">
          {articles.map((a) => (
            <li key={a.slug}>
              <Card className="relative h-full overflow-hidden transition-shadow hover:shadow-elev-2">
                <img src={a.cover} alt="" width={1200} height={630} loading="lazy" decoding="async" className="aspect-[1200/630] w-full object-cover" />
                <CardHeader className="pt-6">
                  <CardTitle as="h2" className="text-h3">
                    <Link to={`/resources/${a.slug}`} className="after:absolute after:inset-0 hover:underline">
                      {a.title}
                    </Link>
                  </CardTitle>
                </CardHeader>
                <CardContent className="grid gap-4">
                  <CardDescription>{a.description}</CardDescription>
                  <p className="text-caption text-muted-foreground">
                    {formatLongDate(a.date)} &middot; {a.minutes} min read &middot; {a.author}
                  </p>
                  <ul className="flex flex-wrap gap-2">
                    {a.tags.map((t) => (
                      <li key={t}>
                        <Badge>{t}</Badge>
                      </li>
                    ))}
                  </ul>
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
