import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync(path.resolve(__dirname, "../styles/index.css"), "utf8");
const rootBlock = /:root \{([\s\S]*?)\n\}/.exec(css)![1];
const darkBlock = /\.dark \{([\s\S]*?)\n\}/.exec(css)![1];

function vars(block: string, base: Record<string, string> = {}) {
  const out = { ...base };
  for (const [, name, value] of block.matchAll(/--([a-z0-9-]+):\s*([^;]+);/g)) out[name] = value.trim();
  return out;
}
const light = vars(rootBlock);
const dark = vars(darkBlock, light);

function resolve(value: string, scope: Record<string, string>): string {
  const ref = /^var\(--([a-z0-9-]+)\)$/.exec(value);
  return ref ? resolve(scope[ref[1]], scope) : value;
}
function luminance(hex: string) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const ratio = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

// Text on its background needs 4.5:1. Component boundaries and focus rings need 3:1.
const TEXT: [string, string][] = [
  ["foreground", "background"], ["muted-foreground", "background"], ["muted-foreground", "muted"], ["subtle", "background"],
  ["primary-foreground", "primary"], ["accent-foreground", "accent"], ["accent", "background"], ["accent", "muted"],
  ["accent-soft-foreground", "accent-soft"], ["success", "background"], ["success", "success-50"], ["warning", "warning-50"],
  ["danger", "background"], ["danger", "danger-50"], ["foreground", "card"], ["muted-foreground", "card"],
];

describe.each([["light", light], ["dark", dark]] as const)("%s theme tokens", (_name, scope) => {
  it.each(TEXT)("%s on %s meets 4.5:1", (fg, bg) => {
    if (scope === dark && (fg.endsWith("-50") || bg.endsWith("-50"))) return; // soft fills are light theme only
    expect(ratio(resolve(`var(--${fg})`, scope), resolve(`var(--${bg})`, scope))).toBeGreaterThanOrEqual(4.5);
  });
  it("focus ring has 3:1 against the background", () => {
    expect(ratio(resolve("var(--ring)", scope), resolve("var(--background)", scope))).toBeGreaterThanOrEqual(3);
  });
});

describe("design tokens", () => {
  it("defines the navy primary and one teal accent", () => {
    expect(light["navy-900"].toLowerCase()).toBe("#0b1f3a");
    expect(light.accent).toBe("var(--accent-600)");
  });
  it("sets the content width to 1280 px and the type scale", () => {
    expect(css).toContain("max-width: 80rem");
    for (const u of ["text-display", "text-h1", "text-h2", "text-h3", "text-h4", "text-body-lg", "text-caption", "num"]) expect(css).toContain(`@utility ${u}`);
    expect(css).toContain("tabular-nums");
  });
  it("respects reduced motion", () => {
    expect(css).toContain("prefers-reduced-motion: reduce");
  });
});
