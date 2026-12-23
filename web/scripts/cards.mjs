// Photographs of the public dashboards for their cards (src/dashboard/cards), taken as a visitor sees them:
//
//   node scripts/cards.mjs https://the-site /tmp/cards burja mura
//
// One page every 25 seconds, as a visitor has 60 requests a minute. Then make them 640 x 400 and WebP, for instance with
// Pillow: Image.open(png).convert("RGB").resize((640, 400)).save("burja.webp", quality=80, method=6).
// A dashboard that is not public is photographed with the invented values of e2e/api.ts, never with real ones: the
// pictures are open to everybody, as is this repository. Add it to INVENTED in Picture.tsx, which writes "example" on it.
// No photograph of a dashboard whose scene needs a credit (radioactivity, CC BY-SA; any map with tiles): nobody could read it on a card.
import { mkdirSync } from 'node:fs';
import { chromium } from '@playwright/test';

const [site, folder, ...slugs] = process.argv.slice(2);
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch();
const visitor = await browser.newContext({ viewport: { width: 1528, height: 1000 }, locale: 'sl-SI', colorScheme: 'light' });
for (const [i, slug] of slugs.entries()) {
  if (i) await new Promise((done) => setTimeout(done, 25_000));
  const page = await visitor.newPage();
  await page.goto(`${site}/dashboards/${slug}`);
  const first = page.locator('main section[data-type]').first();
  await first.waitFor();
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(5000); // scenes come to rest
  const { x, y } = await first.evaluate((e) => {
    const box = e.getBoundingClientRect();
    return { x: box.left - 24, y: box.top + globalThis.scrollY - 24 };
  });
  await page.screenshot({ path: `${folder}/${slug}.png`, fullPage: true, clip: { x, y, width: 1280, height: 800 } });
  await page.close();
}
await browser.close();
