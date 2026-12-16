#!/usr/bin/env node
/**
 * Fault injector for proving the real journeys can fail (a test that cannot go red proves nothing).
 * A tiny HTTPS reverse proxy in front of the real web app that changes ONE response header, like
 * scripts/causation-check.mjs does, but at the network edge so the whole suite can run through it:
 *
 *   node e2e-real/tools/break-proxy.mjs --listen 3443 --target https://localhost:3000 \
 *        --set "content-security-policy=default-src 'none'"          # CSP now blocks every script
 *   node e2e-real/tools/break-proxy.mjs ... --strip set-cookie        # session cookie never arrives
 *   WF_WEB_URL=https://localhost:3443 npm run test:e2e-real
 *
 * Use a production build (`next build && next start`) behind it: next dev's HMR websocket is not proxied.
 * Not a mock: requests and bodies pass through untouched.
 */
import https from 'node:https';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const args = process.argv.slice(2);
const opt = (n, d) => { const i = args.indexOf(`--${n}`); return i >= 0 ? args[i + 1] : d; };
const all = (n) => args.flatMap((a, i) => (a === `--${n}` ? [args[i + 1]] : []));
const listen = Number(opt('listen', '3443'));
const target = new URL(opt('target', 'https://localhost:3000'));
const strip = all('strip').map((h) => h.toLowerCase());
const set = Object.fromEntries(all('set').map((kv) => { const i = kv.indexOf('='); return [kv.slice(0, i).toLowerCase(), kv.slice(i + 1)]; }));

const certDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../certificates');
const tls = { key: readFileSync(path.join(certDir, 'localhost-key.pem')), cert: readFileSync(path.join(certDir, 'localhost.pem')) };

https.createServer(tls, (req, res) => {
  const up = https.request({ host: target.hostname, port: target.port || 443, path: req.url, method: req.method,
    headers: { ...req.headers, host: target.host }, rejectUnauthorized: false }, (r) => {
    const headers = { ...r.headers, ...set };
    for (const h of strip) delete headers[h];
    res.writeHead(r.statusCode || 502, headers);
    r.pipe(res);
  });
  up.on('error', (e) => { res.writeHead(502); res.end(String(e)); });
  req.pipe(up);
}).listen(listen, () => console.log(`break-proxy https://localhost:${listen} -> ${target.origin} strip=[${strip}] set=${JSON.stringify(set)}`));
