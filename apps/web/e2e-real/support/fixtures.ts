/**
 * Test fixtures. The `page` fixture FAILS THE TEST on:
 *   - any console error or uncaught page error
 *   - any Content-Security-Policy violation (console report and the securitypolicyviolation DOM event)
 *   - any HTTP 5xx response, or a request that failed at network level
 * unless the test declared it expected through `expected.allow(...)` (a RegExp tested against
 * "<text> <url>"). Nothing here intercepts or rewrites traffic.
 */
import { test as base, expect, type Page, type Response } from '@playwright/test';
import { API_URL, REFRESH_COOKIE } from './env';
import type { TestUser } from './api';

/** Known defect: billing schema is empty on this stack, so GET billing/subscription/<uid> is a 500 (xfail test in account-admin.spec.ts). */
export const KNOWN_BILLING_500 = /billing\/api\/v1\/billing\/subscription/;

export class Expected {
  readonly patterns: RegExp[] = [];
  allow(re: RegExp) {
    this.patterns.push(re);
  }
  matches(s: string) {
    return this.patterns.some((p) => p.test(s));
  }
}

/**
 * Baseline noise that is the app's normal behaviour, not under test:
 *  - anonymous visitors get 401 from GET /auth-session (no refresh cookie yet);
 *  - favicon.ico 404 (the proxy matcher excludes it and no icon is shipped; reported as a defect, not hidden).
 */
const BASELINE = [/status of 401.*\/auth-session/, /status of 404.*\/favicon\.ico/];

export const test = base.extend<{ expected: Expected }>({
  expected: async ({}, run) => {
    const e = new Expected();
    BASELINE.forEach((re) => e.allow(re));
    await run(e);
  },
  page: async ({ page, expected }, run) => {
    const problems: string[] = [];
    const note = (kind: string, text: string, url = '') => {
      const line = `${kind}: ${text}${url ? ` [${url}]` : ''}`;
      if (!expected.matches(`${text} ${url}`)) problems.push(line);
    };

    await page.addInitScript(() => {
      document.addEventListener('securitypolicyviolation', (e) => {
        console.error(`CSP violation: ${e.violatedDirective} blocked ${e.blockedURI || 'inline'}`);
      });
    });
    page.on('console', (m) => {
      if (m.type() === 'error') note('console.error', m.text(), m.location().url);
      else if (/Content Security Policy/i.test(m.text())) note('CSP', m.text());
    });
    page.on('pageerror', (e) => note('pageerror', String(e.stack || e)));
    page.on('response', (r: Response) => {
      if (r.status() >= 500) note('http', `${r.status()} ${r.request().method()}`, r.url());
    });
    page.on('requestfailed', (r) => {
      const err = r.failure()?.errorText || '';
      if (err.includes('ERR_ABORTED')) return; // navigation/unmount cancelled it
      note('requestfailed', err, r.url());
    });

    await run(page);

    expect(problems, 'console errors / CSP violations / 5xx / failed requests during the journey').toEqual([]);
  },
});

export { expect };

/** The page really rendered: visible text, no Next.js error overlay. A 200 with an empty body must fail here. */
export async function expectRendered(page: Page, mustSee: string | RegExp) {
  await expect(page.getByText(mustSee).first()).toBeVisible();
  const text = (await page.locator('body').innerText()).trim();
  expect(text.length, `page ${page.url()} looks blank (body text ${text.length} chars)`).toBeGreaterThan(20);
}

/** Sign in through the real login form. */
export async function uiLogin(page: Page, u: Pick<TestUser, 'email' | 'password'>) {
  await page.goto('/login');
  await expect(page.getByRole('heading', { level: 1, name: 'Sign In' })).toBeVisible();
  await page.getByLabel('Email').fill(u.email);
  await page.getByLabel('Password').fill(u.password);
  await page.getByRole('button', { name: 'Sign In' }).click();
}

export async function refreshCookie(page: Page) {
  const cookies = await page.context().cookies();
  return cookies.find((c) => c.name === REFRESH_COOKIE);
}

export async function signOut(page: Page) {
  await page.getByRole('button', { name: 'Profile menu' }).click();
  await page.getByRole('menuitem', { name: /Sign Out of Wildframe/ }).click();
}

export { API_URL };
