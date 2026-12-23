import { expect, test } from 'vitest';

import type { Schemas } from '../../api/client';
import { KEYS, REPORTED, River, SEEN } from './data';

// every number here is invented
const river = (first: string, daily: (number | null)[], hourly: (number | null)[] = [], live: (number | null)[] = []) =>
  new River({
    first,
    series: [daily, hourly, live].map((values, i) => ({ key: KEYS[i]!, series_id: 10 + i, entity_id: 1, unit: 'cm', values })),
    attribution: [],
  } as Schemas['SeriesDays']);

test('the checked mean of a day comes before the readings, and the last day is one with a value', () => {
  const r = river('2024-12-30', [100, 101, null, null, null], [null, 200, null, 102, null], [null, null, null, 300, 103, null]);
  expect([...r.values]).toEqual([100, 101, null, 102, 103]);
  expect([r.today, r.live, r.entity]).toEqual([4, 12, 1]);
});

test('a short dip does not end a flood, three days below do', () => {
  const r = river('2000-01-01', [100, 260, 300, 250, 252, 270, 100, 100, 100, 255]);
  expect(r.floods(252)).toEqual([
    { from: 1, to: 5, top: 300, on: 2, days: 3 }, // exactly at the level is not above it
    { from: 9, to: 9, top: 255, on: 9, days: 1 },
  ]);
});

test('a hole in the record does not join two floods', () => {
  const hole = (n: number) => river('2000-01-01', [300, ...Array<null>(n).fill(null), 310]).floods(252).length;
  expect([hole(5), hole(40)]).toEqual([1, 2]);
});

test('years before 1959 are shown, but not ranked nor counted', () => {
  const r = river('1958-12-30', [450, 440, 300, 260, 100]);
  expect(r.floods(252)[0]!.top).toBe(450);
  expect(r.greatest(252, 3)).toEqual([]); // it began before and has its top there
  expect(r.asHigh(260)).toEqual({ days: 2, years: 1, last: 3 });
  expect(r.byMonth(280)[0]).toBeCloseTo(1 / 3);
  expect(r.byMonth(280)[11]).toBeNull();
});

test('what newspapers reported has a source and a date, and rises with the harm', () => {
  for (const r of REPORTED) expect(r.by.length).toBeGreaterThan(0);
  for (const p of [...REPORTED.flatMap((r) => [...r.by]), ...SEEN.map((s) => s.by)]) {
    expect(p.url).toMatch(/^https:/);
    expect(p.day).toMatch(/^\d{4}-\d\d-\d\d$/);
  }
  const ends = REPORTED.flatMap((r) => [r.low, r.high]);
  expect(ends).toEqual([...ends].sort((a, b) => a - b));
});
