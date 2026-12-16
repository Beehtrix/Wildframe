/** Journeys 1, 2, 3, 9: signup, logout, hard reload, wrong password. Real web, real gateway, real services. */
import { test, expect, expectRendered, uiLogin, refreshCookie, signOut, KNOWN_BILLING_500 } from './support/fixtures';
import { api, newUser, registerViaApi } from './support/api';

async function openProfileMenu(page: import('@playwright/test').Page) {
  await page.getByRole('button', { name: 'Profile menu' }).click();
}

test('1. signup, sign in, logged-in home shows the user and sets the httpOnly __Host-wf_refresh cookie', async ({ page }) => {
  const u = newUser('signup');

  await page.goto('/signup');
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  const created = page.waitForResponse((r) => r.url().includes('/auth/api/v1/auth/register') && r.request().method() === 'POST');
  await page.getByLabel('First name').fill(u.firstName);
  await page.getByLabel('Last name').fill(u.lastName);
  await page.getByLabel('Email').fill(u.email);
  await page.getByLabel('Password', { exact: true }).fill(u.password);
  await page.getByLabel('Confirm password').fill(u.password);
  await page.getByRole('button', { name: /sign up|create account|get started/i }).click();
  expect((await created).status()).toBe(201);

  // The app sends a new account to the sign-in form.
  await expect(page).toHaveURL(/\/login$/);
  await expectRendered(page, 'Sign In');

  await uiLogin(page, u);
  await expect(page).toHaveURL(/\/browse$/);
  await expectRendered(page, 'Trending Now');

  await openProfileMenu(page);
  await expect(page.getByText(`${u.firstName} ${u.lastName}`, { exact: true })).toBeVisible();
  await expect(page.getByText(u.email, { exact: true })).toBeVisible();

  const cookie = await refreshCookie(page);
  expect(cookie, '__Host-wf_refresh must be set after login').toBeDefined();
  expect(cookie!.httpOnly).toBe(true);
  expect(cookie!.secure).toBe(true);
  expect(cookie!.path).toBe('/');
  expect(await page.evaluate(() => document.cookie)).not.toContain('__Host-wf_refresh');
});

test('2. sign out clears the session and a protected route redirects to /login', async ({ page }) => {
  const u = newUser('logout');
  const ctx = await api();
  await registerViaApi(ctx, u);

  await uiLogin(page, u);
  await expect(page).toHaveURL(/\/browse$/);
  expect(await refreshCookie(page)).toBeDefined();

  const cleared = page.waitForResponse((r) => r.url().endsWith('/auth-session') && r.request().method() === 'DELETE');
  await signOut(page);
  expect((await cleared).status()).toBeLessThan(300);
  await expect(page).toHaveURL(/\/login$/);
  expect(await refreshCookie(page), 'cookie must be gone after sign out').toBeUndefined();

  await page.goto('/account');
  await expect(page).toHaveURL(/\/login$/);
  await expectRendered(page, 'Sign In');
});

test('3. a hard reload while signed in keeps the session (no bounce to /login)', async ({ page, expected }) => {
  expected.allow(KNOWN_BILLING_500); // /account is visited; see 7x in account-admin.spec.ts
  const u = newUser('reload');
  await registerViaApi(await api(), u);

  await uiLogin(page, u);
  await expect(page).toHaveURL(/\/browse$/);
  await page.goto('/account');
  await expect(page.getByRole('heading', { level: 1, name: 'Account' })).toBeVisible();

  // Server-side session read: GET /auth-session must answer 200 on the reload (AGENTS.md section 26).
  const session = page.waitForResponse((r) => r.url().endsWith('/auth-session') && r.request().method() === 'GET');
  await page.reload();
  expect((await session).status()).toBe(200);
  await expect(page).toHaveURL(/\/account$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Account' })).toBeVisible();
  await expect(page.getByText(u.email).first()).toBeVisible();

  await page.reload();
  await expect(page).toHaveURL(/\/account$/);
  expect(await refreshCookie(page)).toBeDefined();
});

test('9. wrong password shows an error on a rendered page, no session, no blank page', async ({ page, expected }) => {
  expected.allow(/401/); // the browser logs the rejected login as a console error; that is the behaviour under test
  const u = newUser('wrongpw');
  await registerViaApi(await api(), u);

  await uiLogin(page, { email: u.email, password: 'Definitely-Wrong-1!' });
  await expect(page.getByRole('alert').filter({ hasText: /invalid email or password/i })).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
  await expectRendered(page, 'Sign In');
  await expect(page.getByLabel('Email')).toBeVisible();
  expect(await refreshCookie(page)).toBeUndefined();

  // The same form still works with the right password afterwards.
  await page.getByLabel('Password').fill(u.password);
  await page.getByRole('button', { name: 'Sign In' }).click();
  await expect(page).toHaveURL(/\/browse$/);
});
