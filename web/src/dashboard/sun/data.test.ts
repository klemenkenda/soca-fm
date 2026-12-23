import { expect, test } from 'vitest';

import { cloudsOf, shift, steps, sunAt, turns } from './data';

const rise = (from: number) => {
  let ms = from;
  while (sunAt(ms).height < 0) ms += 60_000;
  return (ms - from) / 3_600_000;
};

test('the sun stands where it does over Slovenia', () => {
  // in Ljubljana it rises on 21 June at about 3:12 UTC and on 21 December at about 6:40, without the bending of the light
  expect(Math.abs(rise(Date.UTC(2026, 5, 21, 1)) + 1 - 3.27)).toBeLessThan(0.12);
  expect(Math.abs(rise(Date.UTC(2026, 11, 21, 4)) + 4 - 6.74)).toBeLessThan(0.12);
  const noon = sunAt(Date.UTC(2026, 5, 21, 11, 3));
  expect(noon.height).toBeCloseTo(Math.sin((67.3 * Math.PI) / 180), 2);
  expect(noon.way).toBeCloseTo(0.5, 1);
  expect(sunAt(Date.UTC(2026, 5, 21, 23)).height).toBeLessThan(-0.3);
});

test('clouds are drawn where the counted plants give less than the height of the sun allows, and never before the count changed', () => {
  expect(cloudsOf('2026-06-12', 1034, 0.92)).toBe(0);
  expect(cloudsOf('2026-06-05', 184, 0.92)).toBeGreaterThan(0.7);
  expect(cloudsOf('2025-08-31', 100, 0.9)).toBe(0);
  expect(cloudsOf('2026-06-05', null, 0.9)).toBe(0);
  expect(cloudsOf('2026-06-05', 0, 0.05)).toBe(0); // at night nothing can be said
});

test('the cheapest hour about noon and the dearest in the evening', () => {
  const price = Array.from({ length: 24 }, (_, h) => (h === 13 ? 30 : h === 20 ? 170 : h === 3 ? 5 : 100));
  expect(turns(price)).toEqual({ noon: 13, evening: 20 });
  expect(turns([])).toBeNull();
  expect(turns(price.map((v, h) => (h === 4 ? null : v)))).toBeNull();
});

test('the axis has round steps, with zero among them', () => {
  expect(steps(-495, 1250)).toEqual([0, 500, 1000]);
  expect(steps(-600, 1250)).toEqual([-500, 0, 500, 1000]);
  expect(steps(0, 214, 5)).toEqual([0, 50, 100, 150, 200]);
  expect(shift('2026-03-01', -1)).toBe('2026-02-28');
});
