// The running bands at the foot of a page: what they say, that they run and stop, and that they cover nothing.
import { expect, test, type Page } from '@playwright/test';

import { ALERT, answers, board, EXPECTED, officialWarning, OPERATOR, refusedOn, serveApi } from './api';

test.afterEach(({ page }) => expect(refusedOn(page)).toEqual([]));

const hours = (h: number) => new Date(Date.now() + h * 3_600_000).toISOString();
/** A day on which much goes on. All names are made up. */
function busy() {
  const table = board(answers({ ...OPERATOR, chat: true }));
  const more = (id: number, place: string, last_value: number, level: string) => ({ ...ALERT, alert_id: id, entity_id: 2000 + id, series_id: 3000 + id, subject: `series:${3000 + id}`, place, title: `${place}: high`, last_value, level, opened_at: hours(-id / 10) });
  const gauges = [more(20, 'Zgornji Mlin', 212, 'alarm'), more(21, 'Spodnji Mlin', 88.4, 'warning')];
  table['GET /api/v1/alerts'] = { body: { items: gauges, next: null, attribution: [] } };
  const ahead = (id: number, place: string, from: number, probability: number) => ({ ...EXPECTED, alert_id: id, entity_id: 4000 + id, series_id: 5000 + id, place, title: `${place}: expected`, expected: { ...EXPECTED.expected, from: hours(from), probability } });
  table['GET /api/v1/forecasts/warnings'] = { body: { items: [ahead(30, 'Dolga vas', 14, 0.62), ahead(31, 'Kratka vas', 30, 0.53)], next: null, attribution: [] } };
  const region = (id: number, type: string, severity: number, from: number, to: number, area: string) => officialWarning(id, type, severity, from, to, { area });
  table['official warnings'] = { body: { type: 'FeatureCollection', attribution: [], features: [region(40, 'warning_wind', 2, -3, 9, 'južna Slovenija'), region(41, 'warning_wind', 2, -3, 9, 'osrednja Slovenija'), region(42, 'warning_snow', 2, 12, 30, 'severna Slovenija'), region(43, 'warning_rain', 1, 20, 40, 'južna Slovenija')] } };
  const events = table['GET /api/v1/events']!.body as { items: { event_id: number; type: string }[] };
  events.items.push({ ...events.items[0]!, event_id: 5 }, { ...events.items[2]!, event_id: 6, type: 'intervention_rescue' }, { ...events.items[2]!, event_id: 7, type: 'intervention_hazmat' });
  return table;
}
const foot = (page: Page) => page.locator('[data-bands]');
/** Where the first item of a band stands now. */
const left = (page: Page, band: string) => page.getByRole('region', { name: band, exact: true }).locator('li').first().evaluate((e) => e.getBoundingClientRect().left);

for (const [lang, now, ahead] of [['en', 'Now', 'Ahead'], ['sl', 'Zdaj', 'Kmalu']] as const)
  for (const [width, height] of [[1920, 1080], [1512, 760], [1000, 700]] as const)
    test(`the first page, ${lang}, ${width} wide: two bands at the lower edge that cover nothing`, async ({ page }, info) => {
      await page.setViewportSize({ width, height });
      await page.addInitScript((l) => localStorage.setItem('soca-dt.lang', l), lang);
      await serveApi(page, busy());
      await page.goto('/');
      const first = page.getByRole('region', { name: now, exact: true });
      await expect(first.getByRole('link', { name: /Zgornji Mlin/ })).toHaveAttribute('href', '/situation?alert=20');
      await expect(first.getByRole('link').first()).toContainText('212');
      await expect(page.getByRole('region', { name: ahead, exact: true }).getByRole('link', { name: /Dolga vas/ })).toContainText('62');
      await page.waitForTimeout(1500);
      await page.screenshot({ path: info.outputPath(`first-${lang}-${width}.png`) });
      const box = (await foot(page).boundingBox())!;
      expect(Math.abs(box.y + box.height - height)).toBeLessThanOrEqual(1); // at the edge while the page is at its top
      // the numbers in the menu stay within it, however many there are
      const over = await page.getByRole('navigation').first().evaluate((nav) => [...nav.querySelectorAll('a, a *')].filter((e) => e.getBoundingClientRect().width > 1 && e.getBoundingClientRect().right > nav.getBoundingClientRect().right + 0.5).length);
      expect(over).toBe(0);
      const chat = (await page.locator('button[class*=open]').boundingBox())!;
      expect(chat.y + chat.height).toBeLessThanOrEqual(box.y);
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      const licences = (await page.getByRole('main').getByRole('link', { name: /licences|licence/ }).last().boundingBox())!;
      expect(licences.y + licences.height).toBeLessThanOrEqual((await foot(page).boundingBox())!.y);
      await page.screenshot({ path: info.outputPath(`first-${lang}-${width}-end.png`) });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    });

test('a phone has one band with the most serious of both', async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await serveApi(page, busy());
  await page.goto('/');
  const band = page.getByRole('region', { name: 'Warnings and events' });
  await expect(band.getByRole('link').first()).toContainText('Zgornji Mlin');
  await expect(foot(page).getByRole('region')).toHaveCount(1);
  await expect(band.locator('ul').first()).toContainText('Dolga vas');
  await page.waitForTimeout(1000);
  await page.screenshot({ path: info.outputPath('first-390.png') });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

test('a band runs, stops under the pointer and with the focus, and does not jump when something new comes', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  const table = busy();
  await serveApi(page, table);
  await page.clock.install();
  await page.goto('/');
  const band = page.getByRole('region', { name: 'Now', exact: true });
  await expect(band.locator('ul')).toHaveCount(2); // longer than its place: the second is for the eye only
  const before = await left(page, 'Now');
  await expect.poll(async () => before - (await left(page, 'Now'))).toBeGreaterThan(40);
  await page.mouse.move(640, 720 - 55);
  await page.waitForTimeout(300);
  const held = await left(page, 'Now');
  await page.waitForTimeout(700);
  expect(await left(page, 'Now')).toBe(held);
  // a new alarm comes before all others, and what one is reading stays where it is
  const second = () => band.locator('ul').first().getByRole('link', { name: /ARSO: wind/ }).evaluate((e) => e.getBoundingClientRect().left);
  const at = await second();
  const alerts = table['GET /api/v1/alerts']!.body as { items: object[] };
  alerts.items.unshift({ ...alerts.items[0]!, alert_id: 29, subject: 'series:3029', place: 'Nova vas', opened_at: hours(0) });
  await page.clock.runFor(61_000);
  await expect(band.getByRole('link', { name: /Nova vas/ })).toBeAttached();
  await page.waitForTimeout(300);
  expect(Math.abs((await second()) - at)).toBeLessThan(3);
  // the keyboard: an item that is not in view is brought there, and the band waits
  await page.mouse.move(640, 100);
  const last = band.locator('ul').first().getByRole('link').last();
  await last.focus();
  const [view, item] = [(await band.boundingBox())!, (await last.boundingBox())!];
  expect(item.x).toBeGreaterThanOrEqual(view.x);
  expect(item.x).toBeLessThan(view.x + view.width);
  const stands = await left(page, 'Now');
  await page.waitForTimeout(500);
  expect(await left(page, 'Now')).toBe(stands);
  await last.press('Enter');
  await expect(page).toHaveURL(/\/situation\?|\/alerts/);
});

test('the band of what lies ahead runs slower than that of now', async ({ page }) => {
  await page.setViewportSize({ width: 1000, height: 700 });
  await serveApi(page, busy());
  await page.goto('/');
  await expect(foot(page).locator('ul')).toHaveCount(4); // both run
  const speeds = await foot(page).getByRole('region').evaluateAll((bands) =>
    bands.map((band) => {
      const run = band.querySelector('ul')!.parentElement!.getAnimations()[0]!;
      const { width } = band.querySelector('ul')!.getBoundingClientRect();
      return width / (Number(run.effect!.getComputedTiming().duration) / 1000) / parseFloat(getComputedStyle(band).fontSize);
    }),
  );
  expect(speeds[0]).toBeCloseTo(3.6, 1);
  expect(speeds[1]).toBeCloseTo(2.8, 1);
});

test('whoever wants no motion sees it stand and change item by item', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.setViewportSize({ width: 1280, height: 720 });
  await serveApi(page, busy());
  await page.clock.install();
  await page.goto('/');
  await expect(page.getByRole('region', { name: 'Now', exact: true }).locator('ul')).toHaveCount(2);
  const before = await left(page, 'Now');
  await page.waitForTimeout(600);
  expect(await left(page, 'Now')).toBe(before);
  await page.clock.runFor(7_500);
  await expect.poll(async () => before - (await left(page, 'Now'))).toBeGreaterThan(100);
  const next = await left(page, 'Now');
  await page.waitForTimeout(600);
  expect(await left(page, 'Now')).toBe(next);
});

test('nothing goes on and nothing is expected: a calm line in each band', async ({ page }) => {
  const table = board(answers(OPERATOR));
  const none = { body: { items: [], next: null, attribution: [] } };
  for (const path of ['alerts', 'forecasts/warnings', 'events']) table[`GET /api/v1/${path}`] = none;
  await serveApi(page, table);
  await page.goto('/');
  await expect(foot(page).getByText('No warnings and no events now.')).toBeVisible();
  await expect(foot(page).getByText('No warning is expected.')).toBeVisible();
});

test('on a wall the bands stand at the lower edge too, in larger letters', async ({ page }, info) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.emulateMedia({ colorScheme: 'dark' });
  await serveApi(page, busy());
  await page.goto('/?kiosk=1');
  await expect(foot(page).getByRole('link', { name: /Zgornji Mlin/ })).toBeAttached();
  await page.waitForTimeout(1000);
  await page.screenshot({ path: info.outputPath('wall.png') });
  const box = (await foot(page).boundingBox())!;
  expect(Math.abs(box.y + box.height - 1080)).toBeLessThanOrEqual(1);
});

for (const [lang, now] of [['en', 'Now'], ['sl', 'Zdaj']] as const)
  for (const [width, height] of [[1920, 1080], [1512, 760], [3840, 2160], [390, 844]] as const)
    test(`the situation board, ${lang}, ${width} wide: the bands stand under it, and it still fits the screen`, async ({ page }, info) => {
      await page.setViewportSize({ width, height });
      await page.addInitScript((l) => localStorage.setItem('soca-dt.lang', l), lang);
      await serveApi(page, busy());
      await page.goto('/board');
      if (width > 900) await expect(page.getByRole('region', { name: now, exact: true }).getByRole('link', { name: /Zgornji Mlin/ })).toBeAttached();
      else await expect(foot(page).getByRole('region')).toHaveCount(1);
      await page.waitForTimeout(1500);
      await page.screenshot({ path: info.outputPath(`board-${lang}-${width}.png`) });
      const box = (await foot(page).boundingBox())!;
      expect(Math.abs(box.y + box.height - height)).toBeLessThanOrEqual(1);
      const main = (await page.getByRole('main').boundingBox())!;
      expect(main.y + main.height).toBeLessThanOrEqual(box.y + 1);
      const licences = (await page.getByRole('main').getByRole('link', { name: /licences|licence/ }).last().boundingBox())!;
      expect(licences.y + licences.height).toBeLessThanOrEqual(box.y);
      expect(await page.evaluate(() => document.documentElement.scrollHeight <= window.innerHeight && document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    });
