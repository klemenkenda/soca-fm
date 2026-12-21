// End-to-end paths (plan 15): the built application in Chromium, the API answered from e2e/api.ts.
import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: 'e2e',
  timeout: 30_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL: 'http://127.0.0.1:4179',
    locale: 'en-GB',
    timezoneId: 'Europe/Ljubljana',
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'chromium', testIgnore: /budgets/, use: { ...devices['Desktop Chrome'] } },
    // times are measured with nothing else running: after the paths, one after another
    { name: 'budgets', testMatch: /budgets/, dependencies: ['chromium'], use: { ...devices['Desktop Chrome'] } },
  ],
  webServer: {
    command: 'npx vite preview --port 4179 --strictPort --host 127.0.0.1',
    url: 'http://127.0.0.1:4179',
    reuseExistingServer: !process.env.CI,
  },
});
