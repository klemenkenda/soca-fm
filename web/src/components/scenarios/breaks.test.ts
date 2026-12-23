import { expect, test } from 'vitest';

import { middleOf, radiusOf, seasonOf, spread, viewOf } from './breaks';

const DECEMBER = new Date('2026-12-23T12:00:00Z');

test('the page opens on the reading of the season, by the clock in Slovenia', () => {
  expect(seasonOf(DECEMBER)).toBe('winter');
  expect(seasonOf(new Date('2027-03-31T12:00:00Z'))).toBe('winter');
  expect(seasonOf(new Date('2027-03-31T22:30:00Z'))).toBe('summer'); // the first of April there
  expect(seasonOf(new Date('2027-10-31T23:30:00Z'))).toBe('winter');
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
});

test('a mark stands on the road, and grows with the residents', () => {
  expect(middleOf({ type: 'MultiLineString', coordinates: [[[14, 46], [14.1, 46.1]], [[15, 45], [15.1, 45.1], [15.2, 45.2]]] })).toEqual([45.1, 15.1]);
  expect(middleOf(null)).toBeNull();
  expect(radiusOf(100, 100)).toBe(19);
  expect(radiusOf(25, 100)).toBe(15);
});
