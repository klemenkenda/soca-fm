// The scenes of our public dashboards without their words, for their cards (src/dashboard/cards), as a visitor sees them:
//
//   node scripts/cards.mjs https://the-site /tmp/cards burja mura
//
// One page every 25 seconds, as a visitor has 60 requests a minute. Then cut the best part of 16:10 out of it, 14 points
// clear of the rounded corners, and make it 640 x 400 and WebP, for instance with Pillow:
// scene.crop(box).resize((640, 400), Image.LANCZOS).save("burja.webp", quality=82, method=6).
// A dashboard that is not public is photographed with the invented values of e2e/api.ts, never with real ones: the
// pictures are open to everybody, as is this repository. Add it to INVENTED in Picture.tsx, which writes "example" on it.
// No photograph of a scene that needs a credit (radioactivity, CC BY-SA; any map with tiles): nobody could read it on a
// card. That one, and every dashboard without a scene, has a motif from scripts/build_card_pictures.py.
import { mkdirSync } from 'node:fs';
import { chromium } from '@playwright/test';

/** What lies over a scene: cards, signs, labels. */
const WORDS = ['cards', 'card', 'over', 'usual', 'sign', 'change', 'drawn', 'arrow', 'gate', 'moment', 'spot'].map((c) => `[class*="_${c}_"]`).join(',');

const [site, folder, ...slugs] = process.argv.slice(2);
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch();
const visitor = await browser.newContext({ viewport: { width: 1528, height: 1000 }, deviceScaleFactor: 1.5, locale: 'sl-SI', colorScheme: 'light' });
for (const [i, slug] of slugs.entries()) {
  if (i) await new Promise((done) => setTimeout(done, 25_000));
  const page = await visitor.newPage();
  await page.goto(`${site}/dashboards/${slug}`);
  const scene = page.locator('main section[data-type]').first().locator('[class*="_picture_"], [class*="_drawing_"], [class*="_scene_"]').last();
  await scene.waitFor();
  await page.addStyleTag({ content: `${WORDS}, main section svg text { visibility: hidden !important; }` });
  await page.waitForTimeout(6000); // scenes come to rest
  await scene.screenshot({ path: `${folder}/${slug}.png` });
  await page.close();
}
await browser.close();
