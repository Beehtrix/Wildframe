/** Scans e2e-real/ for anything that would turn a real journey into a mocked one. */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';

// Written as fragments so this file does not match itself.
const J = (...p: string[]) => p.join('');
export const FORBIDDEN: { name: string; re: RegExp }[] = [
  { name: 'route interception', re: new RegExp(J('\\.rou', 'te\\s*\\(')) },
  { name: 'HAR replay / websocket mock', re: new RegExp(J('rou', 'teFromHAR|rou', 'teWebSocket')) },
  { name: 'fulfilled fake response', re: new RegExp(J('\\.ful', 'fill\\s*\\(')) },
  { name: 'import from the mocked e2e dir', re: /from\s+['"](\.\.\/)+e2e\/|from\s+['"]@\/e2e/ },
  { name: 'mock library', re: /\b(msw|nock|sinon|jest\.mock|vi\.mock)\b/ },
  { name: 'mock fixture constant', re: /\b(MOCK_[A-Z_]+|signedIn|signedInAsAdmin|anonymous)\s*\(/ },
];

export function scanText(text: string): string[] {
  return FORBIDDEN.filter((f) => f.re.test(text)).map((f) => f.name);
}

export function scanDir(dir: string, skip: string[] = []): string[] {
  const hits: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === 'node_modules') continue;
      hits.push(...scanDir(full, skip));
    } else if (/\.(ts|tsx|js|mjs|cjs)$/.test(entry) && !skip.includes(entry)) {
      for (const name of scanText(readFileSync(full, 'utf8'))) hits.push(`${full}: ${name}`);
    }
  }
  return hits;
}
