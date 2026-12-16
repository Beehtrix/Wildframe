import { defineConfig, devices } from '@playwright/test';
import { existsSync } from 'node:fs';

/**
 * Real-browser journeys: NO API mocks (see e2e-real/README.md).
 *
 * Separate from playwright.config.ts (mocked specs in ./e2e). This config starts nothing: it targets a
 * RUNNING stack (gateway + web), because a journey that boots its own fake backend proves nothing.
 *
 *   WF_WEB_URL          web app, default https://localhost:3000 (host stack, /home/user/swarm/STACK.md; CI compose: same)
 *   WF_API_URL          gateway, default https://localhost:8000 (also what the web derives from the page host)
 *   WF_BROWSER_PATH     explicit browser binary (e.g. /usr/bin/google-chrome or /opt/pw-browsers/chromium/...)
 *   WF_BROWSER_CHANNEL  Playwright channel (e.g. "chrome")
 *   neither set         CI -> Playwright's bundled chromium (`npx playwright install chromium`);
 *                       locally -> /usr/bin/google-chrome when it exists, else the bundled one.
 */
const WEB_URL = (process.env.WF_WEB_URL || 'https://localhost:3000').replace(/\/$/, '');

function launchOptions() {
  const executablePath = process.env.WF_BROWSER_PATH || process.env.CHROMIUM_PATH;
  if (executablePath) return { executablePath };
  if (process.env.WF_BROWSER_CHANNEL) return { channel: process.env.WF_BROWSER_CHANNEL };
  if (!process.env.CI && existsSync('/usr/bin/google-chrome')) return { executablePath: '/usr/bin/google-chrome' };
  return {};
}

export default defineConfig({
  testDir: './e2e-real',
  testMatch: /.*\.spec\.ts/,
  // Journeys share one stack and create their own unique users, but the gateway rate limits per IP.
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0, // a retried pass hides a flake; fix the flake
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [['github'], ['list']] : [['list']],
  outputDir: './test-results-real',
  use: {
    baseURL: WEB_URL,
    // Self-signed dev certificate (apps/web/certificates). Does not weaken any assertion about the app.
    ignoreHTTPSErrors: true,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  projects: [{ name: 'real-chromium', use: { ...devices['Desktop Chrome'], launchOptions: launchOptions() } }],
});
