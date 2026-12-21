// The budgets of plan 15 step 23 that need a browser: the first page can be used within 2 s, and
// the map moves at 60 frames a second with its default layers. (The size of the first load is
// scripts/budget.mjs.) Answers are as heavy as the live ones. Measured in the page itself, by what
// a person waits for, instead of by Lighthouse, which would be another browser driver to keep.
import { expect, test, type Page } from '@playwright/test';

import { answers, serveApi } from './api';
import { heavy } from './heavy';

const READY_MS = 2000;
/** A frame of 60 Hz lasts 16.7 ms; the clock's grain is allowed for. */
const FRAME_MS = 17.5;

declare global {
  interface Window {
    busyUntil: number;
    frameTimes: number[];
  }
}

const PIXEL = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==',
  'base64',
);

async function open(page: Page) {
  const api = await serveApi(page, heavy(answers()));
  await page.route(/tile\.openstreetmap\.org/, (route) => route.fulfill({ body: PIXEL, contentType: 'image/png' }));
  return api;
}

test('the first page can be used within 2 seconds', async ({ page }, info) => {
  await open(page);
  // an ordinary laptop on an ordinary line: half the speed of this machine, 10 Mbit/s, 40 ms
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: 2 });
  await cdp.send('Network.emulateNetworkConditions', {
    offline: false,
    latency: 40,
    downloadThroughput: (10 * 1024 * 1024) / 8,
    uploadThroughput: (10 * 1024 * 1024) / 8,
  });
  // when the page last did something for so long that a click would have had to wait
  await page.addInitScript(() => {
    window.busyUntil = 0;
    new PerformanceObserver((list) => {
      for (const task of list.getEntries()) window.busyUntil = task.startTime + task.duration;
    }).observe({ type: 'longtask', buffered: true });
  });
  await page.goto('/now'); // the heavier of the first two pages
  const seen = await page.waitForFunction(() => {
    const stations = document.querySelectorAll('svg[role="img"] g circle').length;
    return stations >= 200 && performance.now();
  });
  const shown = (await seen.jsonValue()) as number;
  await page.waitForFunction(() => performance.now() - window.busyUntil > 1000); // quiet for a second
  const ready = Math.max(shown, await page.evaluate(() => window.busyUntil));
  info.annotations.push({ type: 'interactive', description: `${ready.toFixed(0)} ms` });
  console.log(`interactive after ${ready.toFixed(0)} ms (budget ${READY_MS} ms)`);
  expect(ready).toBeLessThan(READY_MS);
});

/** The lengths of the frames while something is done. */
async function framesDuring(page: Page, act: () => Promise<void>): Promise<number[]> {
  await page.evaluate(() => {
    window.frameTimes = [];
    let last = performance.now();
    const next = (at: number) => {
      window.frameTimes.push(at - last);
      last = at;
      if (window.frameTimes.length < 2000) requestAnimationFrame(next);
    };
    requestAnimationFrame(next);
  });
  await act();
  return page.evaluate(() => {
    const out = window.frameTimes.slice(1);
    window.frameTimes = new Array(2000).fill(0); // stops the counting
    return out;
  });
}

const at = (sorted: number[], share: number) => sorted[Math.floor(sorted.length * share)] ?? Infinity;

test('the map pans and zooms at 60 frames a second with its default layers', async ({ page }) => {
  await open(page);
  await page.goto('/map');
  const map = page.getByRole('region', { name: /map/i }).first();
  await expect(map).toBeVisible();
  await expect(page.locator('.leaflet-marker-icon')).toHaveCount(40);
  await page.waitForTimeout(500);
  const box = (await map.boundingBox())!;
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];

  const pan = await framesDuring(page, async () => {
    await page.mouse.move(x, y);
    await page.mouse.down();
    for (let i = 1; i <= 90; i += 1) {
      await page.mouse.move(x + 90 * Math.sin(i / 14), y + 60 * Math.sin(i / 9));
      await page.waitForTimeout(8);
    }
    await page.mouse.up();
  });
  const zoom = await framesDuring(page, async () => {
    for (const by of [-240, -240, 240, 240]) {
      await page.mouse.wheel(0, by);
      await page.waitForTimeout(450);
    }
  });
  for (const [what, frames] of Object.entries({ pan, zoom })) {
    const sorted = [...frames].sort((a, b) => a - b);
    console.log(
      `${what}: ${sorted.length} frames, median ${at(sorted, 0.5).toFixed(1)} ms, ` +
        `9 of 10 under ${at(sorted, 0.9).toFixed(1)} ms, longest ${at(sorted, 0.9999).toFixed(0)} ms`,
    );
    expect(at(sorted, 0.5), `${what}: the usual frame`).toBeLessThan(FRAME_MS);
    expect(at(sorted, 0.9), `${what}: nine frames of ten`).toBeLessThan(2 * FRAME_MS);
  }
});
