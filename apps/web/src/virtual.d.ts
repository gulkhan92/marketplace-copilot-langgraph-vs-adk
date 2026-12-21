declare module "virtual:article-index" {
  import type { ArticleMeta } from "@/content/frontmatter";
  export const index: { meta: ArticleMeta; words: number }[];
}
