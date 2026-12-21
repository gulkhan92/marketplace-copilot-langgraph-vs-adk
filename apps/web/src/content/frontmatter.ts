export type ArticleMeta = {
  title: string;
  slug: string;
  description: string;
  date: string;
  tags: string[];
  cover: string;
  related: string[];
};

/** Frontmatter lines are `key: <JSON value>`, which is valid YAML as well, so JSON.parse reads them. */
export function parseFrontmatter(raw: string): { meta: ArticleMeta; body: string } {
  const match = /^---\n([\s\S]*?)\n---\n?/.exec(raw);
  if (!match) throw new Error("article without frontmatter");
  const meta: Record<string, unknown> = {};
  for (const line of match[1].split("\n")) {
    const at = line.indexOf(":");
    if (at > 0) meta[line.slice(0, at).trim()] = JSON.parse(line.slice(at + 1).trim());
  }
  return { meta: meta as ArticleMeta, body: raw.slice(match[0].length) };
}
