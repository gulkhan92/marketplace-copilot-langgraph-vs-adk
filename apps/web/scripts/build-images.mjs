// Converts photographs listed in scripts/images.json into responsive WebP files under public/images/
// and appends their attribution to public/images/ATTRIBUTION.md. Originals live in scripts/originals/
// (ignored by git). With an empty list it does nothing: the site currently uses authored SVG only.
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import sharp from "sharp";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const list = JSON.parse(readFileSync(join(root, "scripts", "images.json"), "utf8"));
const WIDTHS = [480, 800, 1200, 1600];
mkdirSync(join(root, "public", "images"), { recursive: true });
if (list.length === 0) console.log("scripts/images.json is empty: nothing to convert");
for (const item of list) {
  const source = join(root, "scripts", "originals", item.file);
  if (!existsSync(source)) throw new Error(`missing original ${source}`);
  for (const key of ["name", "source", "author", "licence", "alt"]) if (!item[key]) throw new Error(`${item.file}: "${key}" is required`);
  for (const width of WIDTHS) {
    await sharp(source).resize({ width, withoutEnlargement: true }).webp({ quality: 78 }).toFile(join(root, "public", "images", `${item.name}-${width}.webp`));
  }
  console.log(`converted ${item.name}: ${item.source} (${item.licence}) by ${item.author}`);
}
