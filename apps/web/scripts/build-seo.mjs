// Writes public/sitemap.xml and public/robots.txt from the routes of the public site.
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const site = (process.env.VITE_SITE_URL ?? "https://aldermere.example").replace(/\/$/, "");
const solutions = [...readFileSync(join(root, "src/content/solutions.ts"), "utf8").matchAll(/slug: "([a-z0-9-]+)"/g)].map((m) => m[1]);
const articles = readdirSync(join(root, "src/content/articles")).filter((f) => f.endsWith(".mdx")).map((f) => f.replace(/\.mdx$/, ""));
const paths = [
  "/", "/solutions", ...solutions.map((s) => `/solutions/${s}`), "/platform", "/framework-lab", "/security",
  "/resources", ...articles.map((a) => `/resources/${a}`), "/about", "/contact", "/legal/privacy", "/legal/terms", "/legal/cookies",
];
const xml = `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${paths
  .map((p) => `  <url><loc>${site}${p === "/" ? "" : p}</loc></url>`)
  .join("\n")}\n</urlset>\n`;
writeFileSync(join(root, "public", "sitemap.xml"), xml);
writeFileSync(join(root, "public", "robots.txt"), `User-agent: *\nAllow: /\nDisallow: /app\nDisallow: /login\n\nSitemap: ${site}/sitemap.xml\n`);
console.log(`wrote sitemap.xml with ${paths.length} urls and robots.txt`);
