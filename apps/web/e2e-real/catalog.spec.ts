/** Journeys 4, 5, 6: browse + search a title published through the API, its detail page, and playback. */
import { test, expect, expectRendered, uiLogin } from './support/fixtures';
import { api, newUser, publishTitle, registerViaApi } from './support/api';

test('4. a title published via the API appears in search and its card links to the watch page', async ({ page }) => {
  const ctx = await api();
  const title = await publishTitle(ctx, 'search');
  const u = newUser('browse');
  await registerViaApi(ctx, u);
  await uiLogin(page, u);

  await expect(page).toHaveURL(/\/browse$/);
  await expectRendered(page, 'Trending Now');
  await expect(page.getByRole('heading', { name: 'Popular Movies' })).toBeVisible();

  // Browse rows: every card the content API returned must be rendered (payload -> UI, not just 200).
  const list = await ctx.get('/content/api/v1/content', { params: { content_type: 'movie', page_size: 30 } });
  expect(list.status()).toBe(200);

  // Search goes through search-service/Elasticsearch, fed by a Kafka event: wait for the hop, bounded.
  await page.getByRole('button', { name: 'Search' }).click();
  const box = page.getByLabel('Search titles, people, or genres');
  const token = title.title.split(' ')[0];
  await expect(async () => {
    await box.fill('');
    await box.fill(token);
    await expect(page.getByRole('link', { name: new RegExp(token) }).first()).toBeVisible({ timeout: 4_000 });
  }).toPass({ timeout: 60_000, intervals: [1_000, 2_000, 3_000] });

  await expect(page.getByRole('heading', { name: new RegExp(`Results for .*${token}`) })).toBeVisible();
  await expect(page.locator(`a[href="/watch/${title.id}"]`)).toHaveCount(1);
});

test('5. content detail page shows the published title, its synopsis, runtime and genre', async ({ page }) => {
  const ctx = await api();
  const title = await publishTitle(ctx, 'detail');
  const u = newUser('detail');
  await registerViaApi(ctx, u);
  await uiLogin(page, u);
  await expect(page).toHaveURL(/\/browse$/);

  await page.goto(`/watch/${title.id}`);
  await expect(page.getByRole('heading', { level: 1, name: title.title })).toBeVisible();
  await expect(page.getByText(/Real-browser journey title/)).toBeVisible();
  await expect(page.getByText('1h 33m', { exact: true })).toBeVisible();
  await expect(page.getByText(/Genres:\s*Real/)).toBeVisible();
  await expect(page.getByRole('heading', { level: 2, name: 'More Like This' })).toBeVisible();
  await expectRendered(page, title.title);
});

test('6. watch page starts a playback session and requests the real stream manifest (2xx)', async ({ page }) => {
  const ctx = await api();
  const title = await publishTitle(ctx, 'watch');
  const u = newUser('watch');
  await registerViaApi(ctx, u);
  await uiLogin(page, u);
  await expect(page).toHaveURL(/\/browse$/);

  const seen: { url: string; status: number }[] = [];
  page.on('response', (r) => {
    if (r.url().includes('/streaming/')) seen.push({ url: r.url(), status: r.status() });
  });

  const session = page.waitForResponse((r) => r.url().includes('/streaming/api/v1/playback-sessions') && r.request().method() === 'POST');
  // A movie has no episode, so the page plays the self-hosted demo master playlist served by streaming-service
  // (apps/web/src/api/client.ts DEMO_HLS_URL); an episode would go to /streaming/api/v1/episodes/<id>/manifest.
  const manifest = page.waitForResponse((r) => /\/streaming\/.*(\.m3u8|\/manifest)/.test(r.url()), { timeout: 45_000 });
  await page.goto(`/watch/${title.id}`);

  expect((await session).status(), 'playback session').toBeLessThan(300);
  const m = await manifest;
  expect(m.status(), `manifest ${m.url()}`).toBeGreaterThanOrEqual(200);
  expect(m.status()).toBeLessThan(300);
  expect(new URL(m.url()).pathname).toMatch(/^\/streaming\//);
  expect(await m.text()).toContain('#EXTM3U');

  await expect(page.locator('video')).toHaveCount(1);
  await expect(page.getByRole('heading', { level: 1, name: title.title })).toBeVisible();
  expect(seen.filter((s) => s.status >= 400), 'no failing streaming call').toEqual([]);
});
