/** Journeys 7, 8: account page, admin denial and admin access. */
import { test, expect, expectRendered, uiLogin, KNOWN_BILLING_500 } from './support/fixtures';
import { ADMIN_EMAIL, ADMIN_PASSWORD } from './support/env';
import { adminToken, api, newUser, registerViaApi } from './support/api';

test('7. account page shows the signed-in user and loads profile, subscription, preferences and devices', async ({ page, expected }) => {
  expected.allow(KNOWN_BILLING_500); // isolated in test 7x below
  const u = newUser('account');
  await registerViaApi(await api(), u);
  await uiLogin(page, u);
  await expect(page).toHaveURL(/\/browse$/);

  const profile = page.waitForResponse((r) => /\/users\/api\/v1\/profiles\//.test(r.url()));
  await page.goto('/account');
  await expect(page.getByRole('heading', { level: 1, name: 'Account' })).toBeVisible();
  await expect(page.getByRole('heading', { level: 2, name: 'Profile Information' })).toBeVisible();
  await expect(page.getByText(u.email).first()).toBeVisible();
  await expect(page.getByText(u.firstName).first()).toBeVisible();
  expect((await profile).status()).toBe(200); // the profile row comes from the user.registered Kafka hop

  for (const tab of ['Subscription', 'Preferences', 'Devices']) {
    await page.getByRole('tab', { name: tab }).click();
    await expect(page.getByRole('tab', { name: tab })).toHaveAttribute('data-state', 'active');
    await expectRendered(page, tab);
  }
});

test('8a. a non-admin is denied the admin pages and no admin API is called', async ({ page, expected }) => {
  expected.allow(KNOWN_BILLING_500); // /account is where the denied admin lands
  const u = newUser('nonadmin');
  await registerViaApi(await api(), u);
  await uiLogin(page, u);
  await expect(page).toHaveURL(/\/browse$/);

  const adminCalls: string[] = [];
  page.on('request', (r) => {
    if (/\/admin\/api\//.test(r.url())) adminCalls.push(r.url());
  });
  for (const path of ['/admin', '/admin/users', '/admin/audit']) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/account$/);
    await expect(page.getByRole('heading', { level: 1, name: 'Account' })).toBeVisible();
    await expect(page.getByText('Command Center')).toHaveCount(0);
  }
  expect(adminCalls).toEqual([]);
});

test('8b. an admin signs in and reaches the dashboard and the users page', async ({ page }) => {
  await adminToken(await api()); // make sure the admin account exists
  await uiLogin(page, { email: ADMIN_EMAIL, password: ADMIN_PASSWORD });
  await expect(page).toHaveURL(/\/browse$/);

  await page.goto('/admin');
  await expect(page.getByRole('heading', { level: 1, name: 'Command Center' })).toBeVisible();
  await expect(page.getByText('Admin Console')).toBeVisible();
  await expect(page.getByText(ADMIN_EMAIL, { exact: true })).toBeVisible();
  await expect(page.getByText('Total Users', { exact: true })).toBeVisible();
  await expectRendered(page, 'Traffic overview');

  await page.getByRole('link', { name: 'Users', exact: true }).click();
  await expect(page).toHaveURL(/\/admin\/users$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Users' })).toBeVisible();
});

// Known defect, one strict xfail so it flips when fixed: billing's schema is not created on this stack
// (payout_ledger declared twice, #999; fix pending in #1230), so the account page's subscription call is a 500.
test('7x. account page makes no failing API call (billing subscription 500)', async ({ page }) => {
  test.fail(true, 'billing subscription endpoint 500s: billing schema empty (#999 / #1230)');
  const u = newUser('acctbilling');
  await registerViaApi(await api(), u);
  await uiLogin(page, u);
  await expect(page).toHaveURL(/\/browse$/);
  await page.goto('/account');
  await expect(page.getByRole('tab', { name: 'Subscription' })).toBeVisible();
  await page.getByRole('tab', { name: 'Subscription' }).click();
  await page.waitForLoadState('networkidle');
});
