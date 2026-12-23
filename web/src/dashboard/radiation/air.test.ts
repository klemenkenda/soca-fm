import { expect, test } from 'vitest';

import { daylight, sunAt } from './air';

test('the light follows the sun of the date', () => {
  // sunrise at Kočevje on 2 October is a few minutes after 7:00 by the clock (5:00 UTC)
  expect(sunAt(Date.UTC(2026, 9, 2, 4, 50)).height).toBeLessThan(0);
  expect(sunAt(Date.UTC(2026, 9, 2, 5, 15)).height).toBeGreaterThan(0);
  expect(daylight(Date.UTC(2026, 9, 2, 5))).toBeGreaterThan(0.5);
  // sunset in Ljubljana on 20 June is shortly before 21:00 (19:00 UTC), on 21 December about 16:20 (15:20 UTC)
  expect(sunAt(Date.UTC(2026, 5, 20, 18, 40)).height).toBeGreaterThan(0);
  expect(sunAt(Date.UTC(2026, 5, 20, 19, 10)).height).toBeLessThan(0);
  expect(sunAt(Date.UTC(2026, 11, 21, 15, 35)).height).toBeLessThan(0);
  expect(sunAt(Date.UTC(2026, 11, 21, 15, 5)).height).toBeGreaterThan(0);
  expect(daylight(Date.UTC(2026, 5, 20, 23))).toBe(0);
});
