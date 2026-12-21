// The paths of plan 15's acceptance: open the situation, click a station, see its chart with the
// thresholds; search the catalogue and download a CSV; acknowledge an alert; switch the language.
// (Running a saved scenario waits for plan 14.)
import { expect, test } from '@playwright/test';

import { ALERT, answers, OPERATOR, serveApi } from './api';

test('the situation: a station opens its chart, with the thresholds', async ({ page }) => {
  const api = await serveApi(page, answers());
  await page.goto('/');
  await expect(page.getByRole('heading', { level: 1, name: 'Overview' })).toBeVisible();
  // the open warnings are on the first page
  await expect(page.getByRole('link', { name: ALERT.title })).toBeVisible();
  // a station on the map opens its series
  await page
    .locator('svg[role="img"] g')
    .filter({ has: page.locator('circle') })
    .first()
    .click();
  await expect(page).toHaveURL(/\/series\/2$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Discharge' })).toBeVisible();
  const lines = page.getByRole('list', { name: 'Thresholds' });
  await expect(lines.getByText('Warning: second high-water level, 128 m³/s')).toBeVisible();
  await expect(lines.getByText('Alarm: third high-water level, 173 m³/s')).toBeVisible();
  await expect(page.locator('canvas').first()).toBeVisible(); // the curve itself
  // the forecast of the series, and how good its model was on history
  const forecast = page.getByRole('region', { name: 'Forecast' });
  await expect(forecast.getByRole('heading', { name: 'How good it was on history' })).toBeVisible();
  await expect(forecast.getByRole('table')).toContainText('+60 %');
  expect(api.unexpected).toEqual([]);
});

test('the catalogue: a search finds a series, and its values come as CSV after the licence', async ({ page }) => {
  const api = await serveApi(page, answers());
  await page.goto('/catalogue');
  await page.getByRole('searchbox', { name: /Search/ }).fill('bača');
  // the series in the list below the graph (the graph has a button of the quantity too)
  await page.getByRole('table').getByRole('button', { name: 'Discharge', exact: true }).click();
  const panel = page.getByRole('region', { name: 'Discharge at Bača pri Modreju' });
  await expect(panel.getByText('The last year in numbers')).toBeVisible();
  await panel.getByRole('link', { name: /Download these values as CSV/ }).click();
  const dialog = page.getByRole('dialog', { name: 'Licence of the data' });
  await expect(dialog.getByRole('link', { name: 'CC BY 4.0' })).toBeVisible();
  await dialog.getByRole('checkbox').check();
  const download = page.waitForEvent('download');
  await dialog.getByRole('link', { name: 'Download' }).click();
  // the browser fetches a download outside the page's routes, so the file is checked by its address
  const url = new URL((await download).url());
  expect(url.pathname).toBe('/api/v1/series/2/data');
  expect(url.searchParams.get('format')).toBe('csv');
  expect(api.unexpected).toEqual([]);
});

test('an operator acknowledges an open alert with a note', async ({ page }) => {
  const api = await serveApi(page, answers(OPERATOR));
  await page.goto('/alerts');
  await page.getByRole('button', { name: new RegExp(ALERT.title) }).click();
  await page.getByRole('textbox', { name: /Note/ }).fill('Called the duty officer');
  const sent = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/api/v1/alerts/7/ack'));
  await page.getByRole('button', { name: 'Acknowledge' }).click();
  const request = await sent;
  expect(request.postDataJSON()).toEqual({ note: 'Called the duty officer' });
  expect(request.headers()['x-requested-with']).toBe('soca');
  expect(api.unexpected).toEqual([]);
});

test('the language switches every label, number and date', async ({ page }) => {
  await serveApi(page, answers());
  await page.goto('/series/2');
  await expect(page.getByRole('heading', { level: 1, name: 'Discharge' })).toBeVisible();
  await expect(page.getByText(/131 m³\/s/).first()).toBeVisible();
  await page.getByRole('button', { name: 'Language and theme' }).click();
  await page.getByRole('button', { name: 'Slovensko' }).click();
  await expect(page.locator('html')).toHaveAttribute('lang', 'sl');
  await expect(page.getByRole('navigation').getByRole('link', { name: 'Katalog' })).toBeVisible();
  await expect(page.getByText(/21\. dec\. 2026/).first()).toBeVisible(); // dates in Slovenian
});

test.skip('a saved scenario runs and its result opens', () => {
  // plan 14: there are no scenarios in the API yet
});
