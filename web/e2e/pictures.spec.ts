// Temporary: pictures of the battery page with the answers of e2e/api.ts. Taken out again by a revert.
import { test } from '@playwright/test';
import { ANALYST, answers, board, fromFile, serveApi } from './api';

for (const [name, width, dark, lang] of [['wide-sl', 1360, false, 'sl'], ['dark-en', 1360, true, 'en'], ['phone-sl', 390, false, 'sl'], ['phone-en', 390, true, 'en']] as const)
  for (const solar of [false, true])
    test(`${name} ${solar ? 'with' : 'without'}`, async ({ browser }) => {
      test.setTimeout(90_000);
      const page = await browser.newPage({ viewport: { width, height: 1000 }, colorScheme: dark ? 'dark' : 'light', locale: lang });
      await page.addInitScript((l) => localStorage.setItem('i18nextLng', l), lang);
      await serveApi(page, fromFile(board(answers(ANALYST)), 'battery'));
      await page.goto('/dashboards/battery');
      if (solar) await page.getByRole('button', { name: /solar plant|sončno elektrarno/ }).click();
      const parts = page.locator('section[data-type="battery"]');
      const n = await parts.count();
      for (let i = 0; i < n; i++) {
        await parts.nth(i).scrollIntoViewIfNeeded();
        await page.waitForTimeout(700);
      }
      const at = `pictures/${name}-${solar ? 'with' : 'without'}`;
      for (let i = 0; i < n; i++) await parts.nth(i).screenshot({ path: `${at}-${i}.png` });
      const wide = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
      console.log(`${at}: page ${wide[0]} in window ${wide[1]}`);
    });
