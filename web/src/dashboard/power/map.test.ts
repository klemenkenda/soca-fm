import { crossing, pace, radiusOf } from './map';

test('a line is left at the end by the country it leads to, whichever way it was drawn', () => {
  const north = [[15.6, 46.5], [15.62, 46.58], [15.65, 46.69]];
  const a = crossing({ type: 'LineString', coordinates: north }, 'AT')!;
  const b = crossing({ type: 'MultiLineString', coordinates: [[[15.6, 46.4], [15.6, 46.45]], [...north].reverse()] }, 'AT')!;
  expect(a).toEqual(b);
  expect(a.to[1]).toBeLessThan(a.from[1]); // up, to the north
  const south = crossing({ type: 'LineString', coordinates: [[13.97, 45.69], [14.35, 45.48]] }, 'HR')!;
  expect(south.to[0]).toBeGreaterThan(south.from[0]);
  expect(south.to[1]).toBeGreaterThan(south.from[1]);
});

test('sizes and speeds go with the power', () => {
  expect(radiusOf(400) / radiusOf(100)).toBeCloseTo(2);
  expect(pace(-800)).toBe(pace(800));
  expect(pace(800)).toBeGreaterThan(pace(100));
});
