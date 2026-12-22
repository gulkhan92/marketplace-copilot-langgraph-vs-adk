import { defineConfig, devices } from "@playwright/test";

const PORT = 4173;

// The application tests sign in with the demo accounts of the repository's .env (never committed).
try {
  process.loadEnvFile(new URL("../../.env", import.meta.url));
} catch {
  /* without it the application tests skip themselves */
}

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 1, // a retried test is reported as flaky, never as passed silently
  reporter: [["list"]],
  use: { baseURL: `http://localhost:${PORT}`, trace: "retain-on-failure" },
  expect: { toHaveScreenshot: { maxDiffPixelRatio: 0.02, animations: "disabled" } },
  snapshotPathTemplate: "{testDir}/__screenshots__/{testFilePath}/{arg}{ext}",
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  // The production build, served as a single page application.
  webServer: {
    command: "npm run build && npm run preview",
    url: `http://localhost:${PORT}`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
