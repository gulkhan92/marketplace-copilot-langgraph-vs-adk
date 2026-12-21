import { describe, expect, it } from "vitest";
import { articleBySlug, articles, parseFrontmatter, relatedArticles } from "./articles";

describe("articles", () => {
  it("loads the four articles newest first with the project as author", () => {
    expect(articles).toHaveLength(4);
    expect(new Set(articles.map((a) => a.slug)).size).toBe(4);
    expect(articles.every((a) => a.author === "Marketplace Intelligence Copilot project")).toBe(true);
    const dates = articles.map((a) => a.date);
    expect([...dates].sort().reverse()).toEqual(dates);
  });

  it("computes a reading time from the body, not the frontmatter", () => {
    for (const a of articles) {
      expect(a.minutes).toBeGreaterThanOrEqual(2);
      expect(a.minutes).toBeLessThan(10);
    }
  });

  it("has tags, a cover and related posts that exist", () => {
    for (const a of articles) {
      expect(a.tags.length).toBeGreaterThan(0);
      expect(a.cover).toMatch(/^\/images\/.+\.svg$/);
      expect(relatedArticles(a.related)).toHaveLength(a.related.length);
      expect(a.related).not.toContain(a.slug);
    }
  });

  it("finds an article by slug and returns nothing for an unknown one", () => {
    expect(articleBySlug("compiling-metric-queries")?.title).toMatch(/metric queries/i);
    expect(articleBySlug("nope")).toBeUndefined();
  });

  it("parses frontmatter of JSON values and rejects a file without it", () => {
    const { meta, body } = parseFrontmatter('---\ntitle: "T"\ntags: ["a", "b"]\n---\nBody text');
    expect(meta).toMatchObject({ title: "T", tags: ["a", "b"] });
    expect(body).toBe("Body text");
    expect(() => parseFrontmatter("no frontmatter")).toThrow("without frontmatter");
  });
});
