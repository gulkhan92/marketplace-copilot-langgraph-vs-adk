// Copies the published benchmark summary (docs/benchmarks/latest.json) into public/, where the
// Framework Lab page and the home page read it. Run before every build.
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const source = join(root, "..", "..", "docs", "benchmarks", "latest.json");
const target = join(root, "public", "benchmarks", "latest.json");
if (!existsSync(source)) {
  console.error(`missing ${source}: run \`make bench-report\` first`);
  process.exit(1);
}
mkdirSync(dirname(target), { recursive: true });
copyFileSync(source, target);
console.log("synced docs/benchmarks/latest.json");
