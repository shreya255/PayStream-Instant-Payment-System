import { defineConfig } from "@playwright/test";

const PORT = 8021;

/** Runs against the built web app, served by a real API on a new, temporary database. */
export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  workers: 1,
  retries: 0,
  reporter: "list",
  use: {
    baseURL: `http://localhost:${PORT}`,
    // Set E2E_CHANNEL=msedge (or chrome) to use an installed browser instead of Playwright's.
    channel: process.env.E2E_CHANNEL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: `${process.env.E2E_PYTHON ?? "python"} e2e/server.py ${PORT}`,
    url: `http://localhost:${PORT}/health/ready`,
    timeout: 90_000,
    reuseExistingServer: false,
  },
});
