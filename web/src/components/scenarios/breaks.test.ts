import { expect, test } from 'vitest';

import { lessInWinter, middleOf, radiusOf, seasonOf, spread, viewOf, worstOf } from './breaks';

const DECEMBER = new Date('2026-12-23T12:00:00Z');

test('the page opens on the reading of the season, by the clock in Slovenia', () => {
  expect(seasonOf(DECEMBER)).toBe('winter');
  expect(seasonOf(new Date('2027-03-31T12:00:00Z'))).toBe('winter');
  expect(seasonOf(new Date('2027-03-31T22:30:00Z'))).toBe('summer'); // the first of April there
  expect(seasonOf(new Date('2027-10-31T23:30:00Z'))).toBe('winter');
});

test('nobody is not fewer than ten, and neither hides those who are affected', () => {
  expect(worstOf({ none: 410, longer: 0 })).toBe('none');
  expect(worstOf({ none: 0, longer: 610 })).toBe('longer');
  expect(worstOf({ none: null, longer: 610 })).toBe('longer');
  expect(worstOf({ none: null, longer: 0 })).toBe('few');
  expect(worstOf({ none: 0, longer: 0 })).toBe('nobody');
});

test('fewer in winter is told from more', () => {
  const effect = (none: number | null, longer: number | null) => ({ none, longer, at: {}, minutes: null });
  expect(lessInWinter(effect(0, 700), effect(0, 800))).toBe(true);
  expect(lessInWinter(effect(410, 0), effect(0, 800))).toBe(false); // without a way is worse, not less
  expect(lessInWinter(effect(0, 800), effect(0, 700))).toBe(false);
});

test('an address says the view, and a wrong one is not followed', () => {
  expect(viewOf(new URLSearchParams(), DECEMBER)).toEqual({ reading: 'winter', facility: 'hospital', list: 'none', place: 1 });
  expect(viewOf(new URLSearchParams('reading=summer&facility=fire_station&list=longer&place=7'), DECEMBER)).toEqual({
    reading: 'summer', facility: 'fire_station', list: 'longer', place: 7,
  });
  expect(viewOf(new URLSearchParams('reading=spring&facility=x&list=&place=-2'), DECEMBER).place).toBe(1);
});

test('no mark lies on another, not even from the same place', () => {
  const spots = [...Array(20).keys()].map((i) => ({ x: i < 12 ? 50 : 50 + i * 4, y: 50, r: 11 + (i % 8) }));
  const out = spread(spots);
  for (let i = 0; i < out.length; i++)
    for (let j = i + 1; j < out.length; j++) expect(Math.hypot(out[i]!.x - out[j]!.x, out[i]!.y - out[j]!.y)).toBeGreaterThan(out[i]!.r + out[j]!.r);
  expect(spread(spots)).toEqual(out);
  const far = [{ x: 0, y: 0, r: 11 }, { x: 90, y: 0, r: 11 }];
  expect(spread(far)).toEqual(far);
  // six on one point at the edge: all stay inside, and apart
  const inside = spread(Array.from({ length: 6 }, () => ({ x: 2, y: 60, r: 14 })), { left: 0, top: 0, right: 300, bottom: 200 });
  for (const [i, a] of inside.entries()) {
    expect(a.x).toBeGreaterThanOrEqual(a.r - 0.01);
    for (const b of inside.slice(i + 1)) expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThan(a.r + b.r);
  }
});

test('a mark stands on the road, and grows with the residents', () => {
  expect(middleOf({ type: 'MultiLineString', coordinates: [[[14, 46], [14.1, 46.1]], [[15, 45], [15.1, 45.1], [15.2, 45.2]]] })).toEqual([45.1, 15.1]);
  expect(middleOf(null)).toBeNull();
  expect(radiusOf(100, 100)).toBe(19);
  expect(radiusOf(25, 100)).toBe(15);
});
