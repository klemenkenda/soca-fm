import { expect, test } from 'vitest';

import type { Schemas } from '../../api/client';
import { GAUGES, KEYS, LEAST, Station } from './data';

// every number here is invented
const station = (first: string, level: (number | null)[], flow: (number | null)[], gauge: 'petanjci' | 'radgona' = 'petanjci') =>
  new Station(
    { first, attribution: [], series: [level, flow].map((values, i) => ({ key: KEYS[i + (gauge === 'radgona' ? 2 : 0)]!, series_id: i, entity_id: 7, unit: '', values })) } as Schemas['SeriesDays'],
    gauge,
  );
const days = (n: number, of: (i: number) => number) => Array.from({ length: n }, (_, i) => of(i));

test('the level at a flow is read at that flow, though its days lie to one side', () => {
  const flow = days(20, (i) => 100 + i / 2); // all of them above 100
  const s = station('2000-01-01', flow.map((f) => 150 + 80 * Math.log(f / 100)), flow);
  expect(s.atFlow(100, 2000)).toEqual({ level: expect.closeTo(150, 6), days: 20 });
});

test('days with another flow, without a flow and too few days tell nothing', () => {
  const s = station('2000-01-01', days(30, () => 150), [...days(LEAST - 1, () => 100), ...days(10, () => 130), ...Array<null>(13).fill(null)]);
  expect(s.atFlow(100, 2000)).toBeNull();
  expect(s.atFlow(130, 2000)).toEqual({ level: 150, days: 10 });
});

test('the first months of 1956 at Petanjci are left out, at Gornja Radgona they stay', () => {
  const [level, flow] = [days(200, (i) => (i <= 105 ? 120 : 200)), days(200, () => 100)]; // 15 April is day 105
  expect(station('1956-01-01', level, flow).atFlow(100, 1956)).toEqual({ level: 200, days: 94 });
  expect(station('1956-01-01', level, flow, 'radgona').atFlow(100, 1956)!.days).toBe(200);
});

test('a year without days is a hole and not a guess, and the first and last ten years are compared', () => {
  const n = 366 + 365 + 365; // 2000 to 2002
  const s = station('2000-01-01', days(n, (i) => (i < 366 ? 200 : 180)).map((v, i) => (i >= 366 && i < 731 ? null : v)), days(n, () => 100));
  expect(s.byYear(100).map((y) => [y.year, y.at && Math.round(y.at.level)])).toEqual([[2000, 200], [2001, null], [2002, 180]]);
  const long = station('2000-01-01', days(20 * 366, (i) => (i < 3660 ? 200 : 150)), days(20 * 366, () => 100));
  expect(long.sunk(100)).toBeCloseTo(50, 0);
  expect(long.sunk(500)).toBeNull();
});

test('both zeros are older than the levels', () => {
  expect(GAUGES.petanjci.since < '1956-01-01' && GAUGES.radgona.since < '1952-01-01').toBe(true);
});
