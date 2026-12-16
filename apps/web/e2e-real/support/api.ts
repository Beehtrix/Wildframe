/**
 * Setup-only API helpers (seed data through the real gateway, never through UI clicks).
 * These are plain HTTP calls to the real services: nothing here intercepts or fakes a response.
 */
import { request, type APIRequestContext } from '@playwright/test';
import { ADMIN_EMAIL, ADMIN_PASSWORD, API_URL, PASSWORD, RUN_ID } from './env';

export interface TestUser {
  email: string;
  password: string;
  firstName: string;
  lastName: string;
}

export function newUser(tag: string): TestUser {
  const local = `e2e-real-${RUN_ID}-${tag}-${Math.random().toString(36).slice(2, 10)}`;
  return { email: `${local}@example.com`, password: PASSWORD, firstName: 'Real', lastName: tag[0].toUpperCase() + tag.slice(1) };
}

export async function api(): Promise<APIRequestContext> {
  return request.newContext({ baseURL: API_URL, ignoreHTTPSErrors: true });
}

const AUTH = '/auth/api/v1/auth';

export async function registerViaApi(ctx: APIRequestContext, u: TestUser) {
  const r = await ctx.post(`${AUTH}/register`, {
    data: { email: u.email, password: u.password, first_name: u.firstName, last_name: u.lastName },
  });
  if (r.status() !== 201) throw new Error(`register ${u.email} -> ${r.status()} ${await r.text()}`);
}

export async function loginViaApi(ctx: APIRequestContext, email: string, password: string): Promise<string> {
  const r = await ctx.post(`${AUTH}/login`, { data: { email, password } });
  if (r.status() !== 200) throw new Error(`login ${email} -> ${r.status()} ${await r.text()}`);
  return (await r.json()).access_token as string;
}

/** Admin access token. The admin is whoever ADMIN_EMAILS names; register it first if the stack has none yet. */
export async function adminToken(ctx: APIRequestContext): Promise<string> {
  await ctx.post(`${AUTH}/register`, {
    data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD, first_name: 'Demo', last_name: 'Admin' },
  }); // 201 first time, 409 afterwards: both fine
  try {
    return await loginViaApi(ctx, ADMIN_EMAIL, ADMIN_PASSWORD);
  } catch (e) {
    throw new Error(`${e}\nSet WF_ADMIN_EMAIL / WF_ADMIN_PASSWORD to an account listed in auth-service ADMIN_EMAILS.`);
  }
}

export interface PublishedTitle {
  id: string;
  title: string;
}

/** Create a genre + movie and publish it through the content API (the admin helper of the e2e framework's stack). */
export async function publishTitle(ctx: APIRequestContext, tag = 'title'): Promise<PublishedTitle> {
  const token = await adminToken(ctx);
  const h = { Authorization: `Bearer ${token}` };
  const sfx = `${RUN_ID}${Math.random().toString(36).slice(2, 8)}`;
  const g = await ctx.post('/content/api/v1/genres', { headers: h, data: { name: `Real${sfx}`, slug: `real-${sfx}` } });
  if (g.status() !== 201) throw new Error(`create genre -> ${g.status()} ${await g.text()}`);
  const genreId = (await g.json()).id;
  // distinctive single token so search matches only this title
  const title = `Quokkazebra${sfx} ${tag}`;
  const c = await ctx.post('/content/api/v1/content', {
    headers: h,
    data: {
      title, slug: `quokka-${sfx}`, description: `Real-browser journey title ${sfx}`,
      content_type: 'movie', duration_minutes: 93, genre_ids: [genreId],
    },
  });
  if (c.status() !== 201) throw new Error(`create content -> ${c.status()} ${await c.text()}`);
  const id = (await c.json()).id as string;
  const p = await ctx.post(`/content/api/v1/content/${id}/publish`, { headers: h, data: { status: 'published' } });
  if (p.status() !== 200) throw new Error(`publish -> ${p.status()} ${await p.text()}`);
  return { id, title };
}
