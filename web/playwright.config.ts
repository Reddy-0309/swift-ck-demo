import { defineConfig, devices } from "@playwright/test";

// Runs against the full stack with demo data. See "Browser tests" in the README.
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  workers: 4,
  timeout: 30_000,
  expect: { timeout: 8_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  // Without this, a control that never appears waits for the whole test.
  use: { actionTimeout: 10_000, baseURL: process.env.E2E_URL ?? "http://localhost:8080", trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
