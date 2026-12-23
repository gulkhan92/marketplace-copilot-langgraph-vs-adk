import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { CSP, SECURITY_HEADERS } from "../csp";

// Vitest runs from apps/web.
const caddyfile = readFileSync(resolve(process.cwd(), "../../infra/Caddyfile"), "utf8");

describe("content security policy", () => {
  it("has strict scripts and no wildcard, eval or plugin content", () => {
    const directives = Object.fromEntries(CSP.split("; ").map((d) => [d.split(" ")[0], d]));
    expect(directives["script-src"]).toBe("script-src 'self'");
    expect(directives["default-src"]).toBe("default-src 'self'");
    expect(directives["object-src"]).toBe("object-src 'none'");
    expect(directives["frame-ancestors"]).toBe("frame-ancestors 'none'");
    expect(CSP).not.toMatch(/unsafe-eval|\*/);
  });

  it("is the same policy and header set as the proxy configuration", () => {
    for (const [name, value] of Object.entries(SECURITY_HEADERS)) {
      expect(caddyfile, name).toContain(`${name} "${value}"`);
    }
  });
});
