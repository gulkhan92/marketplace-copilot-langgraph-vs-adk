import { lazy, type ComponentType, type LazyExoticComponent } from "react";
import { index } from "virtual:article-index";
import { readingMinutes } from "@/lib/format";
import type { ArticleMeta } from "./frontmatter";

export type { ArticleMeta } from "./frontmatter";
export { parseFrontmatter } from "./frontmatter";
export type MdxComponents = Record<string, ComponentType<any>>; // eslint-disable-line @typescript-eslint/no-explicit-any
export type Article = ArticleMeta & {
  Content: LazyExoticComponent<ComponentType<{ components?: MdxComponents }>>;
  minutes: number;
  author: string;
};

// The index (frontmatter and word counts) is built from the files by a small Vite plugin, so the
// site chrome, which lists the articles, does not pull the article bodies into the main bundle.
// The bodies are separate chunks, loaded when an article is opened.
const bodies = import.meta.glob<{ default: ComponentType<{ components?: MdxComponents }> }>("./articles/*.mdx");

export const AUTHOR = "Marketplace Intelligence Copilot project";

/** Articles, newest first. */
export const articles: Article[] = index
  .map(({ meta, words }) => ({
    ...meta,
    Content: lazy(bodies[`./articles/${meta.slug}.mdx`]),
    minutes: readingMinutes(words),
    author: AUTHOR,
  }))
  .sort((a, b) => b.date.localeCompare(a.date) || a.title.localeCompare(b.title));

export const articleBySlug = (slug: string) => articles.find((a) => a.slug === slug);
export const relatedArticles = (slugs: string[]) =>
  slugs.map(articleBySlug).filter((a): a is Article => Boolean(a));
