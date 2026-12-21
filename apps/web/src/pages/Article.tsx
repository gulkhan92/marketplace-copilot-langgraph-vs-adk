import { Suspense, type ComponentProps } from "react";
import { Link, useParams } from "react-router";
import { Breadcrumb } from "@/components/ui/breadcrumb";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { absoluteUrl, Seo } from "@/lib/seo";
import { articleBySlug, relatedArticles } from "@/content/articles";
import { site } from "@/content/site";
import { formatLongDate } from "@/lib/format";
import NotFound from "./NotFound";

const mdxComponents = {
  h2: (p: ComponentProps<"h2">) => <h2 className="mb-3 mt-10 text-h3" {...p} />,
  h3: (p: ComponentProps<"h3">) => <h3 className="mb-2 mt-8 text-h4" {...p} />,
  p: (p: ComponentProps<"p">) => <p className="my-4 text-body-lg" {...p} />,
  ul: (p: ComponentProps<"ul">) => <ul className="my-4 list-disc space-y-2 pl-6 text-body-lg" {...p} />,
  ol: (p: ComponentProps<"ol">) => <ol className="my-4 list-decimal space-y-2 pl-6 text-body-lg" {...p} />,
  strong: (p: ComponentProps<"strong">) => <strong className="font-semibold" {...p} />,
  code: (p: ComponentProps<"code">) => <code className="rounded bg-muted px-1.5 py-0.5 text-[0.9em]" {...p} />,
  a: ({ href = "", children, ...rest }: ComponentProps<"a">) =>
    href.startsWith("/") ? (
      <Link to={href} className="font-semibold text-accent underline underline-offset-4">
        {children}
      </Link>
    ) : (
      <a href={href} className="font-semibold text-accent underline underline-offset-4" target="_blank" rel="noreferrer noopener" {...rest}>
        {children}
      </a>
    ),
};

export default function Article() {
  const { slug = "" } = useParams();
  const article = articleBySlug(slug);
  if (!article) return <NotFound />;
  const related = relatedArticles(article.related);
  const { Content } = article;
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "TechArticle",
    headline: article.title,
    description: article.description,
    datePublished: article.date,
    author: { "@type": "Organization", name: article.author },
    publisher: { "@type": "Organization", name: site.name },
    image: absoluteUrl("/images/og-default.png"),
    mainEntityOfPage: absoluteUrl(`/resources/${article.slug}`),
  };
  return (
    <>
      <Seo title={article.title} description={article.description} path={`/resources/${article.slug}`} type="article" jsonLd={jsonLd} />
      <article>
        <div className="border-b border-border bg-muted">
          <div className="container-page max-w-4xl py-12">
            <Breadcrumb items={[{ label: "Home", href: "/" }, { label: "Resources", href: "/resources" }, { label: article.title }]} />
            <h1 className="mt-6 text-h1">{article.title}</h1>
            <p className="mt-4 text-body-lg text-muted-foreground">{article.description}</p>
            <p className="mt-5 text-sm text-muted-foreground">
              By {article.author} &middot; {formatLongDate(article.date)} &middot; {article.minutes} min read
            </p>
            <ul className="mt-4 flex flex-wrap gap-2">
              {article.tags.map((t) => (
                <li key={t}>
                  <Badge>{t}</Badge>
                </li>
              ))}
            </ul>
          </div>
        </div>
        <div className="container-page max-w-3xl py-10">
          <img src={article.cover} alt="" width={1200} height={630} className="mb-8 aspect-[1200/630] w-full rounded-xl border border-border object-cover" />
          <Suspense fallback={<Skeleton className="h-96 w-full" />}>
            <Content components={mdxComponents} />
          </Suspense>
        </div>
      </article>
      {related.length > 0 ? (
        <aside aria-labelledby="related-title" className="border-t border-border bg-muted">
          <div className="container-page py-12">
            <h2 id="related-title" className="text-h3">Related posts</h2>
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
        </aside>
      ) : null}
    </>
  );
}
