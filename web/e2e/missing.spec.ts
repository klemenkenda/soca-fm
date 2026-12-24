// The operators' page of missing data (D-204) in a real browser: the mouse finds the cell under it, a year opens to
// its months, and nothing is wider than a phone. The counts are made up.
import { type Page, expect, test } from '@playwright/test';

import { OPERATOR, answers, serveApi } from './api';

const cell = (start: string, came: number, due: number) => ({
  start, came, due, missing: Math.max(0, due - came), series: 3, short: came < due ? 1 : 0, silent: 0, untold: 0,
  whole: came === 0 ? 1 : 0, doubtful: 0, hidden: 0, fewer: false,
});
const days = Array.from({ length: 31 }, (_, i) => new Date(Date.UTC(2026, 10, 23 + i)).toISOString().slice(0, 10));
const years = Array.from({ length: 120 }, (_, i) => `${1907 + i}-01-01`);
const months = Array.from({ length: 12 }, (_, i) => `1910-${String(i + 1).padStart(2, '0')}-01`);

async function serve(page: Page) {
  const api = await serveApi(page, answers(OPERATOR));
  const row = (cells: object[]) => ({
    source: 'nib_buoy', feed: '', title: 'Buoy', first: '1907-01-01T00:00:00Z', last: '2026-12-22T00:00:00Z', live: true,
    due: 1000, missing: 200, complete: false, delay_h: 30, delay_from: 'guess', cells,
  });
  const at = '2026-12-23T10:00:00Z';
  const fetched = { source: 'arso_meteo', title: 'Archive', live: false, complete: false, missing: 0, fetching: { missing: 112398, total: 113839, paused: false } };
  const coming = [
    { ...row(days.map((d) => cell(d, 72, 72))), ...fetched, feed: 'daily' },
    { ...row([]), ...fetched, feed: 'monthly', due: 0, first: null, last: null },
  ];
  const place = { place: 7, name: 'Test station', series: 1, missing: 24, cells: [{ start: days[3], due: 24, came: 0, missing: 24, whole: 1 }] };
  const quiet = (n: number, why: string | null) => ({ source: 'arso_live', feed: 'obs', place: n, name: `Quiet station with a long name ${n}`, silent: 1, of: 40, since: new Date(Date.UTC(2026, 11, 22 - n, 9)).toISOString(), why });
  await page.route('**/api/v1/ops/silent-stations', (route) => route.fulfill({ json: { stations: Array.from({ length: 12 }, (_, i) => quiet(i + 1, i ? null : 'absent')) } }));
  // both answers depend on what is asked for
  await page.route('**/api/v1/ops/missing?*', (route) =>
    route.fulfill({
      json: new URL(route.request().url()).searchParams.get('span') === 'all'
        ? { span: 'all', unit: 'year', starts: years, counted_at: at, irregular: [], rows: [row(years.map((y, i) => cell(y, i === 3 ? 200 : 365, 365)))] }
        : { span: 'month', unit: 'day', starts: days, counted_at: at, irregular: [], rows: [row(days.map((d, i) => cell(d, i === 3 ? 48 : 72, 72))), ...coming] },
    }));
  await page.route('**/api/v1/ops/missing/nib_buoy?*', (route) => {
    const near = new URL(route.request().url()).searchParams.get('unit') === 'month';
    const cells = near ? months.map((m, i) => cell(m, i < 5 ? 0 : 30, 30)) : days.map((d) => cell(d, 72, 72));
    return route.fulfill({ json: { source: 'nib_buoy', feed: '', title: 'Buoy', unit: near ? 'month' : 'day', starts: near ? months : days, cells, n_places: near ? 0 : 1, places: near ? [] : [place] } });
  });
  return api;
}

test('missing data: the cell under the mouse, a source with its places, a year with its months', async ({ page }) => {
  const api = await serve(page);
  await page.goto('/ops/missing');
  const strip = page.getByRole('slider', { name: 'Buoy Vida (NIB), missing by time' });
  const over = async (i: number, of: number, click = false) => {
    await strip.first().scrollIntoViewIfNeeded(); // the mouse goes by the window
    const box = (await strip.first().boundingBox())!;
    const [x, y] = [box.x + (box.width * (i + 0.5)) / of, box.y + box.height / 2];
    await (click ? page.mouse.click(x, y) : page.mouse.move(x, y));
  };
  await strip.waitFor();
  await expect(page.getByRole('link', { name: 'Quiet station with a long name 1', exact: true })).toBeVisible();
  await expect(page.getByText('2 more, silent for longer')).toBeVisible();
  await over(3, 31);
  await expect(page.getByText('48 of about 72 values came')).toBeVisible();
  await page.getByRole('button', { name: 'Buoy Vida (NIB)' }).click();
  await expect(page.getByRole('link', { name: 'Test station' })).toBeVisible();

  await page.getByRole('button', { name: 'Everything' }).click();
  await expect(strip.first()).toHaveAttribute('aria-valuemax', '119');
  await over(3, 120, true);
  await expect(page.getByText('Each cell is a month.')).toBeVisible();
  await strip.nth(1).press('Home');
  await expect(strip.nth(1)).toHaveAttribute('aria-valuetext', 'January 1910: 0 of about 30 values came');
  await page.getByRole('button', { name: '31 days' }).click();
  await expect(page.getByRole('link', { name: 'Test station' })).toBeVisible();
  expect(api.unexpected).toEqual([]);
});

test('missing data on a phone: nothing is cut off', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await serve(page);
  await page.goto('/ops/missing');
  await page.getByRole('slider').first().waitFor();
  for (const span of ['31 days', 'Everything']) {
    await page.getByRole('button', { name: span }).click();
    await page.getByRole('slider').first().press('End');
    if (span === '31 days') await expect(page.getByRole('link', { name: 'Still being downloaded' })).toHaveCount(2);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  }
});

test('the last 24 hours fit a phone and open to their places', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await serve(page);
  const hours = Array.from({ length: 25 }, (_, i) => new Date(Date.UTC(2026, 11, 22, 9 + i)).toISOString());
  const hour = (h: string, i: number) => ({ start: h, came: i === 5 ? 1 : 3, due: i > 23 ? 0 : 3, missing: i === 5 ? 2 : 0, series: 3, short: i === 5 ? 2 : 0, silent: 0 });
  await page.route('**/api/v1/ops/missing-hours', (route) =>
    route.fulfill({ json: { starts: hours, rows: [{ source: 'nib_buoy', feed: '', due: 72, missing: 2, complete: false, cells: hours.map(hour) }] } }));
  await page.route('**/api/v1/ops/missing-hours/nib_buoy?*', (route) =>
    route.fulfill({ json: { source: 'nib_buoy', feed: '', starts: hours, waiting: [hours[24]], n_places: 1, places: [{ place: 7, name: 'Test station', series: 2, missing: 2, cells: [{ start: hours[5], due: 2, came: 0, missing: 2 }] }] } }));
  await page.goto('/ops/missing');
  await page.getByRole('button', { name: '24 hours' }).click();
  const strip = page.getByRole('slider', { name: 'Buoy Vida (NIB), missing by time' });
  await strip.press('Home');
  await expect(strip).toHaveAttribute('aria-valuetext', '22 December, 10:00 – 11:00: complete: 3 values came');
  await page.getByRole('button', { name: 'Buoy Vida (NIB)' }).click();
  await expect(page.getByRole('slider', { name: 'Test station, missing by time' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
  if (process.env.SHOT) await page.screenshot({ path: '/tmp/hours-phone.png', fullPage: true });
});
