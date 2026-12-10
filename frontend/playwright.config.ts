import { defineConfig, devices } from "@playwright/test";

/**
 * Critical-journey end-to-end tests. They drive a running stack (frontend + API +
 * Postgres + Redis); they do not start one. Point E2E_BASE_URL at the frontend,
 * e.g. `docker compose up -d --wait api frontend` then `npm run test:e2e`.
 * The stack must allow login without email verification
 * (SENTINEL_REQUIRE_EMAIL_VERIFICATION=false, the .env.example default).
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "off",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        // Optional: reuse an already-installed Chromium instead of `npx playwright install`.
        launchOptions: process.env.PLAYWRIGHT_CHROMIUM_PATH ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_PATH } : {},
      },
    },
  ],
});
