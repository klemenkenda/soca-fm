import { expect, test } from 'vitest';

import { inside, sequential, WIND } from './geo';

const square = (a: number, b: number) => [[a, a], [b, a], [b, b], [a, b], [a, a]];

test('a point in a polygon, in its hole and in one of many', () => {
  const holed = { type: 'Polygon', coordinates: [square(0, 10), square(4, 6)] };
  expect(inside(holed, 2, 2)).toBe(true);
  expect(inside(holed, 5, 5)).toBe(false);
  expect(inside(holed, 11, 5)).toBe(false);
  expect(inside({ type: 'MultiPolygon', coordinates: [[square(0, 1)], [square(20, 30)]] }, 25, 21)).toBe(true);
  expect(inside({ type: 'Point', coordinates: [1, 1] }, 1, 1)).toBe(false);
});

test('the classes of the wind begin at whole km/h', () => {
  const edges = sequential([0.4, 3.6, 7.2, 11.5, 14.8, 23.4, 41.8], WIND).edges;
  expect(edges.length).toBeGreaterThan(2);
  expect(edges.every(Number.isInteger)).toBe(true);
});
