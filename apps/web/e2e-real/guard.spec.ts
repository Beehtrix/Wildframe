import { test, expect } from '@playwright/test';
import path from 'node:path';
import { scanDir, scanText } from './support/guard';

test('e2e-real contains no mocks (no request interception, no mocked fixtures)', () => {
  // guard.ts itself holds the patterns (as fragments), so skip only that file.
  expect(scanDir(__dirname, ['guard.ts'])).toEqual([]);
});

test('the guard can fail: it flags interception and mock fixtures', () => {
  const bad = ['await page.', 'route("**/api", r => r.', 'fulfill({}))'].join('');
  expect(scanText(bad)).toEqual(expect.arrayContaining(['route interception', 'fulfilled fake response']));
  const mocked = ["import { signed", "In } from '../e2", "e/fixtures'; signed", "In(page)"].join('');
  expect(scanText(mocked)).toEqual(expect.arrayContaining(['import from the mocked e2e dir', 'mock fixture constant']));
  expect(scanText('await page.goto("/login")')).toEqual([]);
  expect(path.basename(__dirname)).toBe('e2e-real');
});
