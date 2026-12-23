// Checks the size of the production build against the budget in bundle-budget.json.
// Sizes are gzip bytes, which is what a browser downloads. Run after `vite build`.
// Usage: node scripts/check-bundle-budget.mjs [--json]   (exit code 1 when over budget)
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const dist = join(root, "dist");
const budget = JSON.parse(readFileSync(join(root, "bundle-budget.json"), "utf8"));
const kb = (n) => `${(n / 1024).toFixed(1)} kB`;

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}

const files = walk(join(dist, "assets"));
const gz = (file) => gzipSync(readFileSync(file)).length;
const js = files.filter((f) => f.endsWith(".js")).map((f) => ({ name: f.slice(dist.length + 1), size: gz(f) }));
const css = files.filter((f) => f.endsWith(".css")).map((f) => gz(f));

// The entry chunk is the script the HTML loads first; everything else is loaded on demand.
const html = readFileSync(join(dist, "index.html"), "utf8");
const entryName = /src="\/(assets\/[^"]+\.js)"/.exec(html)?.[1];
const entry = js.find((c) => c.name === entryName);
if (!entry) {
  console.error("entry chunk not found in dist/index.html");
  process.exit(1);
}
const preloaded = [...html.matchAll(/modulepreload"[^>]*href="\/(assets\/[^"]+\.js)"/g)].map((m) => m[1]);
const initial = entry.size + js.filter((c) => preloaded.includes(c.name) && c.name !== entry.name).reduce((s, c) => s + c.size, 0);
const largest = js.reduce((a, b) => (b.size > a.size ? b : a));

const measured = {
  initialJs: initial,
  largestChunk: largest.size,
  totalJs: js.reduce((s, c) => s + c.size, 0),
  totalCss: css.reduce((s, c) => s + c, 0),
};
let failed = false;
console.log("Bundle size (gzip) against the budget");
for (const [key, limit] of Object.entries(budget.gzipBytes)) {
  const over = measured[key] > limit;
  failed ||= over;
  console.log(`${over ? "OVER " : "ok   "} ${key.padEnd(13)} ${kb(measured[key]).padStart(10)} / ${kb(limit)}${key === "largestChunk" ? `  (${largest.name})` : ""}`);
}
if (process.argv.includes("--json")) console.log(JSON.stringify(measured));
if (failed) {
  console.error("The build is over budget. Remove weight or raise the limit in bundle-budget.json with a reason.");
  process.exit(1);
}
