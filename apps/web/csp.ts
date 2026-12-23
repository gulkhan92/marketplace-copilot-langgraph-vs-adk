/**
 * Response headers for the production build of the web application. The same policy is set in
 * `infra/Caddyfile` for the proxy in front of it, and a test (src/security.test.ts) keeps the
 * two equal. The policy allows nothing the application does not use: scripts and styles come
 * from the build, images are the build's own or inline data, fonts are self-hosted, and requests
 * go to the same origin (the API is served below /api).
 *
 * Scripts are strict: no inline code, no eval. Styles also allow inline `<style>` elements,
 * because two libraries add them at runtime: the toast library (its stylesheet) and the dialog
 * scroll lock (rules with computed values, so a hash cannot cover them). The browser test
 * (e2e/csp.spec.ts) shows the build produces no other violation.
 */
export const CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "font-src 'self'",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

export const SECURITY_HEADERS: Record<string, string> = {
  "Content-Security-Policy": CSP,
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "X-Frame-Options": "DENY",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
};
