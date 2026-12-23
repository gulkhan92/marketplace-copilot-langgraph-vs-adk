import mdx from "@mdx-js/rollup";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import remarkFrontmatter from "remark-frontmatter";
import remarkGfm from "remark-gfm";
import remarkMdxFrontmatter from "remark-mdx-frontmatter";
import { defineConfig, type Plugin } from "vitest/config";
import { SECURITY_HEADERS } from "./csp.ts";
import { parseFrontmatter } from "./src/content/frontmatter.ts";

const ARTICLES = path.resolve(import.meta.dirname, "src/content/articles");

/** `virtual:article-index`: the frontmatter and word count of every article, read from the files. */
function articleIndex(): Plugin {
  const id = "virtual:article-index";
  return {
    name: "article-index",
    resolveId: (source) => (source === id ? `\0${id}` : null),
    load(loaded) {
      if (loaded !== `\0${id}`) return null;
      const entries = readdirSync(ARTICLES)
        .filter((f) => f.endsWith(".mdx"))
        .map((f) => {
          const { meta, body } = parseFrontmatter(readFileSync(path.join(ARTICLES, f), "utf8"));
          if (meta.slug !== f.replace(/\.mdx$/, "")) throw new Error(`${f}: slug must match the file name`);
          return { meta, words: body.split(/\s+/).filter(Boolean).length };
        });
      return `export const index = ${JSON.stringify(entries)};`;
    },
  };
}

/** Preloads the Latin subset of the self-hosted font, which text on every page needs. */
function preloadLatinFont(): Plugin {
  return {
    name: "preload-latin-font",
    transformIndexHtml: {
      order: "post",
      handler(html, ctx) {
        const file = Object.keys(ctx.bundle ?? {}).find((f) => /inter-latin-wght-normal-.*\.woff2$/.test(f));
        if (!file) return html;
        return html.replace("</head>", `  <link rel="preload" as="font" type="font/woff2" crossorigin href="/${file}" />\n  </head>`);
      },
    },
  };
}

const api = process.env.VITE_API_PROXY ?? "http://localhost:8000";

export default defineConfig({
  plugins: [
    articleIndex(),
    preloadLatinFont(),
    { enforce: "pre", ...mdx({ include: /\.mdx$/, remarkPlugins: [remarkGfm, remarkFrontmatter, remarkMdxFrontmatter] }) },
    react({ include: /\.(mdx|tsx|ts)$/ }),
    tailwindcss(),
  ],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  server: { port: 5173, proxy: { "/api": api } },
  // The development server needs inline scripts for hot reload, so only the production build is served under the policy.
  preview: { port: 4173, proxy: { "/api": api }, headers: SECURITY_HEADERS },
  build: {
    target: "es2022",
    sourcemap: false,
    chunkSizeWarningLimit: 700,
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    include: ["src/**/*.test.{ts,tsx}"],
    // The gate of the plan (Phase 12): at least 70 percent of statements and lines.
    coverage: {
      provider: "v8",
      include: ["src/**"],
      exclude: ["src/test/**", "src/**/*.test.{ts,tsx}", "src/vite-env.d.ts"],
      reporter: ["text-summary", "text"],
      thresholds: { statements: 70, lines: 70 },
    },
  },
});
