// Authors the site's illustrations as SVG (no photographs, no people). Run: npm run illustrations
// The output is committed under public/images/. The shapes are schematic: they carry no data values.
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import sharp from "sharp";

const out = join(dirname(fileURLToPath(import.meta.url)), "..", "public", "images");
mkdirSync(out, { recursive: true });

const C = { navy: "#0B1F3A", navy2: "#12305A", accent: "#22B8CF", accentDim: "#0B7285", white: "#FFFFFF", mist: "#C9D6E6", amber: "#F2B84B", line: "rgba(255,255,255,0.18)" };
const FONT = 'font-family="Inter, Helvetica, Arial, sans-serif"';

const svg = (w, h, title, body) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="${title}"><title>${title}</title>` +
  `<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${C.navy}"/><stop offset="1" stop-color="${C.navy2}"/></linearGradient>` +
  `<linearGradient id="fade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${C.accent}" stop-opacity="0.45"/><stop offset="1" stop-color="${C.accent}" stop-opacity="0"/></linearGradient></defs>` +
  `<rect width="${w}" height="${h}" fill="url(#bg)"/>${grid(w, h)}${body}</svg>\n`;
const grid = (w, h) => {
  let s = "";
  for (let x = 0; x <= w; x += 60) s += `<line x1="${x}" y1="0" x2="${x}" y2="${h}" stroke="${C.line}" stroke-width="0.5" opacity="0.35"/>`;
  for (let y = 0; y <= h; y += 60) s += `<line x1="0" y1="${y}" x2="${w}" y2="${y}" stroke="${C.line}" stroke-width="0.5" opacity="0.35"/>`;
  return s;
};
const text = (x, y, t, size = 22, fill = C.white, extra = "") => `<text x="${x}" y="${y}" ${FONT} font-size="${size}" fill="${fill}" ${extra}>${t}</text>`;
const rect = (x, y, w, h, fill, r = 8, extra = "") => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${fill}" ${extra}/>`;
const path = (d, stroke, width = 4, fill = "none", extra = "") => `<path d="${d}" fill="${fill}" stroke="${stroke}" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round" ${extra}/>`;
const smooth = (pts) => pts.map(([x, y], i) => (i ? `L${x} ${y}` : `M${x} ${y}`)).join(" ");
const panel = (x, y, w, h) => rect(x, y, w, h, "rgba(255,255,255,0.06)", 14, `stroke="rgba(255,255,255,0.22)"`);
const node = (x, y, w, h, label, fill = "rgba(255,255,255,0.10)") =>
  rect(x, y, w, h, fill, 14, `stroke="rgba(255,255,255,0.35)"`) + text(x + w / 2, y + h / 2 + 7, label, 22, C.white, `text-anchor="middle" font-weight="600"`);

function bars(x, y, w, h, vals, fill = C.accent, gap = 10) {
  const bw = (w - gap * (vals.length - 1)) / vals.length;
  return vals.map((v, i) => rect(x + i * (bw + gap), y + h - v * h, bw, v * h, fill, 5)).join("");
}
const wave = (x0, y0, w, h, f, n = 40) => Array.from({ length: n + 1 }, (_, i) => [x0 + (w * i) / n, y0 + h - f(i / n) * h]);

const files = {};

files["hero-dashboard"] = svg(1200, 750, "Illustration of an analytics dashboard with tiles, a trend line and bar charts",
  rect(60, 60, 1080, 630, "rgba(7,20,38,0.55)", 22, `stroke="rgba(255,255,255,0.25)"`) +
  rect(60, 60, 200, 630, "rgba(255,255,255,0.05)", 22) +
  [0, 1, 2, 3, 4].map((i) => rect(90, 110 + i * 56, 140, 14, i === 0 ? C.accent : "rgba(255,255,255,0.25)", 7)).join("") +
  [["GMV", 0], ["Orders", 1], ["On-time rate", 2], ["Review score", 3]].map(([t, i]) =>
    panel(290 + i * 210, 100, 190, 110) + text(308 + i * 210, 136, t, 18, C.mist) + rect(308 + i * 210, 156, 110, 18, "rgba(255,255,255,0.35)", 6) + path(`M308 ${196} h0`, "none")).join("") +
  panel(290, 240, 560, 280) + text(312, 276, "Revenue by month", 18, C.mist) +
  path(smooth(wave(320, 300, 500, 190, (t) => 0.35 + 0.4 * t + 0.1 * Math.sin(t * 14))), C.accent, 5) +
  path(`${smooth(wave(320, 300, 500, 190, (t) => 0.35 + 0.4 * t + 0.1 * Math.sin(t * 14)))} L820 490 L320 490 Z`, "none", 0, "url(#fade)") +
  path(smooth(wave(320, 300, 500, 190, (t) => 0.3 + 0.38 * t)), C.amber, 3, "none", `stroke-dasharray="10 8"`) +
  panel(880, 240, 230, 280) + text(900, 276, "By state", 18, C.mist) + bars(905, 300, 180, 190, [0.9, 0.7, 0.55, 0.4, 0.3, 0.22], C.accent) +
  panel(290, 550, 820, 110) + text(312, 586, "Ask the copilot: which states had the most late deliveries?", 20, C.white) + rect(312, 606, 360, 14, "rgba(255,255,255,0.3)", 7));

files["revenue"] = svg(1200, 750, "Illustration of a revenue line with a moving average",
  panel(80, 80, 1040, 590) + text(120, 140, "Revenue", 28, C.white, `font-weight="600"`) + text(120, 176, "with moving average and year-over-year line", 20, C.mist) +
  path(`${smooth(wave(140, 220, 940, 380, (t) => 0.3 + 0.5 * t + 0.12 * Math.sin(t * 16)))} L1080 600 L140 600 Z`, "none", 0, "url(#fade)") +
  path(smooth(wave(140, 220, 940, 380, (t) => 0.3 + 0.5 * t + 0.12 * Math.sin(t * 16))), C.accent, 6) +
  path(smooth(wave(140, 220, 940, 380, (t) => 0.28 + 0.46 * t)), C.amber, 4, "none", `stroke-dasharray="14 10"`) +
  path(smooth(wave(140, 220, 940, 380, (t) => 0.2 + 0.4 * t + 0.1 * Math.sin(t * 16 - 1.2))), C.mist, 3, "none", `opacity="0.7"`));

files["logistics"] = svg(1200, 750, "Illustration of a delivery time distribution with an on-time threshold",
  panel(80, 80, 1040, 590) + text(120, 140, "Delivery days", 28, C.white, `font-weight="600"`) + text(120, 176, "distribution and the estimated-date threshold", 20, C.mist) +
  bars(140, 220, 940, 380, [0.1, 0.25, 0.5, 0.82, 1, 0.78, 0.5, 0.32, 0.2, 0.14, 0.09, 0.06, 0.04, 0.03, 0.02], C.accent, 12) +
  path("M760 210 V610", C.amber, 4, "none", `stroke-dasharray="12 8"`) + text(776, 236, "estimated date", 20, C.amber));

files["customer-voice"] = svg(1200, 750, "Illustration of review topics as bars with a sentiment trend",
  panel(80, 80, 520, 590) + text(116, 140, "Topics", 28, C.white, `font-weight="600"`) +
  [0.95, 0.8, 0.66, 0.52, 0.4, 0.3].map((v, i) => rect(116, 190 + i * 74, 440 * v, 30, i % 2 ? C.accentDim : C.accent, 8) + rect(116, 228 + i * 74, 200, 10, "rgba(255,255,255,0.3)", 5)).join("") +
  panel(630, 80, 490, 590) + text(666, 140, "Sentiment over time", 28, C.white, `font-weight="600"`) +
  path(smooth(wave(670, 200, 410, 360, (t) => 0.55 + 0.25 * Math.sin(t * 7) - 0.2 * t)), C.accent, 5) +
  path("M670 380 H1080", C.line, 2, "none", `stroke-dasharray="6 8"`));

files["sellers"] = svg(1200, 750, "Illustration of a Pareto curve of seller revenue",
  panel(80, 80, 1040, 590) + text(120, 140, "Seller revenue", 28, C.white, `font-weight="600"`) + text(120, 176, "ranked bars and the cumulative share", 20, C.mist) +
  bars(140, 220, 940, 380, [1, 0.72, 0.55, 0.42, 0.33, 0.26, 0.2, 0.16, 0.12, 0.1, 0.08, 0.06, 0.05, 0.04, 0.03], C.accent, 12) +
  path("M150 560 C 330 330, 520 260, 1070 235", C.amber, 5));

files["copilot"] = svg(1200, 750, "Illustration of a supervisor routing a question to three workers, then a composer and a verifier",
  node(80, 310, 200, 90, "Question") + path("M280 355 H340", C.mist, 4) +
  node(340, 310, 230, 90, "Supervisor", "rgba(34,184,207,0.25)") +
  [["Analytics", 120], ["Reviews", 310], ["Forecast", 500]].map(([t, y]) => path(`M570 355 C 620 355, 620 ${y + 45}, 670 ${y + 45}`, C.mist, 3) + node(670, y, 210, 90, t)).join("") +
  [165, 355, 545].map((y) => path(`M880 ${y} C 920 ${y}, 920 355, 960 355`, C.mist, 3)).join("") +
  node(960, 310, 190, 90, "Verify", "rgba(242,184,75,0.25)") +
  text(80, 690, "Plan, run tools, compose from tool results, verify every number", 22, C.mist));

files["forecast"] = svg(1200, 750, "Illustration of a revenue forecast with a widening prediction interval",
  panel(80, 80, 1040, 590) + text(120, 140, "Forecast", 28, C.white, `font-weight="600"`) + text(120, 176, "with a widening prediction interval, marked indicative", 20, C.mist) +
  path(smooth(wave(140, 220, 520, 380, (t) => 0.35 + 0.35 * t + 0.08 * Math.sin(t * 12))), C.accent, 6) +
  path("M660 410 L1080 340 L1080 580 L660 470 Z", "none", 0, "rgba(34,184,207,0.25)") +
  path("M660 440 L1080 460", C.amber, 5, "none", `stroke-dasharray="14 10"`) + path("M660 210 V610", C.line, 2, "none", `stroke-dasharray="6 8"`));

files["secure-infrastructure"] = svg(1200, 750, "Illustration of layered infrastructure with a shield, schematic and without data",
  [0, 1, 2].map((i) => rect(300, 480 - i * 130, 600, 100, "rgba(255,255,255,0.08)", 16, `stroke="rgba(255,255,255,0.3)"`) + [0, 1, 2, 3].map((j) => rect(340 + j * 130, 510 - i * 130, 90, 14, "rgba(255,255,255,0.35)", 7)).join("") + `<circle cx="860" cy="${530 - i * 130}" r="9" fill="${i === 1 ? C.amber : C.accent}"/>`).join("") +
  path("M600 90 L720 130 V230 C720 300 670 340 600 370 C530 340 480 300 480 230 V130 Z", C.accent, 6, "rgba(34,184,207,0.2)") + path("M550 230 L588 268 L655 190", C.white, 8));

files["team-collaboration"] = svg(1200, 750, "Illustration of a planning board with cards in three columns",
  [0, 1, 2].map((c) => panel(100 + c * 340, 100, 320, 550) + rect(124 + c * 340, 130, 150, 18, C.accent, 9) +
    [0, 1, 2, 3].slice(0, 4 - c).map((r) => rect(124 + c * 340, 180 + r * 112, 272, 92, "rgba(255,255,255,0.12)", 12, `stroke="rgba(255,255,255,0.28)"`) + rect(144 + c * 340, 202 + r * 112, 180, 12, "rgba(255,255,255,0.5)", 6) + rect(144 + c * 340, 226 + r * 112, 120, 10, "rgba(255,255,255,0.3)", 5)).join("")).join(""));

files["region-skyline"] = svg(1200, 750, "Stylized city skyline, an abstract illustration",
  Array.from({ length: 22 }, (_, i) => { const h = 120 + ((i * 97) % 330); const w = 38 + ((i * 53) % 40); const x = 40 + i * 51; return rect(x, 620 - h, w, h, i % 3 === 0 ? "rgba(34,184,207,0.45)" : "rgba(255,255,255,0.14)", 3, `stroke="rgba(255,255,255,0.3)"`) + [0, 1, 2, 3].map((k) => rect(x + 8, 640 - h + k * 40, 8, 10, "rgba(255,255,255,0.5)", 2)).join(""); }).join("") +
  `<rect x="0" y="620" width="1200" height="130" fill="rgba(7,20,38,0.6)"/>` + text(40, 700, "Brazil, 27 states", 24, C.mist));

const cover = (title, body) => svg(1200, 630, title, body);
files["article-frameworks"] = cover("Illustration of two graphs side by side", [0, 1].map((k) => panel(80 + k * 540, 100, 500, 430) + [[170, 230], [330, 170], [330, 300], [440, 235]].map(([x, y]) => `<circle cx="${x + k * 540}" cy="${y + 40}" r="${k ? 22 : 28}" fill="${k ? C.amber : C.accent}"/>`).join("") + path(`M${170 + k * 540} 270 L${330 + k * 540} 210 M${170 + k * 540} 270 L${330 + k * 540} 340 M${330 + k * 540} 210 L${440 + k * 540} 275 M${330 + k * 540} 340 L${440 + k * 540} 275`, C.mist, 4)).join(""));
files["article-metrics"] = cover("Illustration of a metric specification compiled into a query", panel(80, 120, 440, 390) + [0, 1, 2, 3].map((i) => rect(110, 160 + i * 80, 320 - (i % 2) * 70, 24, "rgba(255,255,255,0.4)", 8)).join("") + path("M540 315 H660 M630 285 L660 315 L630 345", C.accent, 7) + panel(680, 120, 440, 390) + [0, 1, 2, 3, 4].map((i) => rect(710, 160 + i * 64, 360 - (i % 3) * 60, 18, i === 0 ? C.accent : "rgba(255,255,255,0.35)", 6)).join(""));
files["article-security"] = cover("Illustration of table rows with some rows hidden behind a shield", [0, 1, 2, 3, 4, 5].map((i) => rect(120, 100 + i * 70, 620, 52, i % 3 === 1 ? "rgba(34,184,207,0.35)" : "rgba(255,255,255,0.1)", 10, `stroke="rgba(255,255,255,0.3)"`)).join("") + path("M900 140 L1010 180 V290 C1010 360 960 400 900 430 C840 400 790 360 790 290 V180 Z", C.accent, 6, "rgba(34,184,207,0.2)") + path("M855 290 L890 325 L950 250", C.white, 8));
files["article-retrieval"] = cover("Illustration of two ranked lists merging into one", [0, 1].map((k) => panel(80 + k * 330, 110, 270, 410) + [0, 1, 2, 3, 4].map((i) => rect(105 + k * 330, 150 + i * 70, 220 - i * 22, 36, k ? C.amber : C.accent, 8)).join("")).join("") + path("M750 315 H850 M820 285 L850 315 L820 345", C.mist, 6) + panel(880, 110, 250, 410) + [0, 1, 2, 3, 4].map((i) => rect(905, 150 + i * 70, 200 - i * 20, 36, i % 2 ? C.amber : C.accent, 8)).join(""));

for (const [name, content] of Object.entries(files)) writeFileSync(join(out, `${name}.svg`), content);

// Open Graph image: social platforms do not render SVG, so this one is a PNG.
const og = svg(1200, 630, "Aldermere, decision intelligence for online marketplaces",
  `<rect x="80" y="80" width="64" height="64" rx="14" fill="${C.navy}" stroke="rgba(255,255,255,0.4)"/><path d="M96 130 112 98l16 32h-8.4L112 113.2 104.4 130z" fill="#fff"/><circle cx="112" cy="127" r="4.4" fill="${C.accent}"/>` +
  text(168, 128, "Aldermere", 54, C.white, `font-weight="700"`) + text(80, 330, "Decision intelligence", 78, C.white, `font-weight="700"`) + text(80, 420, "for online marketplaces", 78, C.white, `font-weight="700"`) +
  text(80, 530, "Revenue, delivery and customer feedback in one platform.", 30, C.mist));
await sharp(Buffer.from(og)).png().toFile(join(out, "og-default.png"));
console.log(`wrote ${Object.keys(files).length} illustrations and og-default.png to ${out}`);
