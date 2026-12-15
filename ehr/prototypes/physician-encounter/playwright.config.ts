import { defineConfig } from "@playwright/test";

// Own server, own browser profile (Playwright gives every test a fresh context). Chromium path: the
// pre-installed one if PW_CHROMIUM is set, otherwise Playwright's own download (npx playwright install chromium).
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:4312",
    launchOptions: process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {},
  },
  webServer: {
    command: "npm run preview",
    url: "http://127.0.0.1:4312",
    reuseExistingServer: false,
    timeout: 30_000,
  },
});
