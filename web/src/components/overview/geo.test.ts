import { expect, test } from 'vitest';

import { inside } from './geo';

const square = (a: number, b: number) => [[a, a], [b, a], [b, b], [a, b], [a, a]];

test('a point in a polygon, in its hole and in one of many', () => {
  const holed = { type: 'Polygon', coordinates: [square(0, 10), square(4, 6)] };
  expect(inside(holed, 2, 2)).toBe(true);
  expect(inside(holed, 5, 5)).toBe(false);
  expect(inside(holed, 11, 5)).toBe(false);
  expect(inside({ type: 'MultiPolygon', coordinates: [[square(0, 1)], [square(20, 30)]] }, 25, 21)).toBe(true);
  expect(inside({ type: 'Point', coordinates: [1, 1] }, 1, 1)).toBe(false);
});
