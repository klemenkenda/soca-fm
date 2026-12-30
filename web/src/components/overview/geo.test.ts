import { expect, test } from 'vitest';

import { COUNTRY, inside, viewOf, WIDTH } from './geo';

const square = (a: number, b: number) => [[a, a], [b, a], [b, b], [a, b], [a, a]];

test('a point in a polygon, in its hole and in one of many', () => {
  const holed = { type: 'Polygon', coordinates: [square(0, 10), square(4, 6)] };
  expect(inside(holed, 2, 2)).toBe(true);
  expect(inside(holed, 5, 5)).toBe(false);
  expect(inside(holed, 11, 5)).toBe(false);
  expect(inside({ type: 'MultiPolygon', coordinates: [[square(0, 1)], [square(20, 30)]] }, 25, 21)).toBe(true);
  expect(inside({ type: 'Point', coordinates: [1, 1] }, 1, 1)).toBe(false);
});

test('a part of the country fills the drawing, and what is outside is not shown', () => {
  const view = viewOf([14, 46, 14.4, 46.2], 420);
  const [x, y] = view.project(14.2, 46.1);
  expect(x).toBeCloseTo(210, 5);
  expect(y).toBeCloseTo(view.height / 2, 0);
  const [lon, lat] = view.unproject(x, y);
  expect(lon).toBeCloseTo(14.2, 9);
  expect(lat).toBeCloseTo(46.1, 9);
  expect(view.shows(14.39, 46.19)).toBe(true);
  expect(view.shows(14.5, 46.1)).toBe(false);
  expect(COUNTRY.shows(14.5, 46.1)).toBe(true);
  expect(viewOf([14, 46, 14.4, 46.2]).width).toBe(WIDTH);
});
