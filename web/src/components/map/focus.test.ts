import { cornersOf, lies, partsOf, warned, type Focus } from './focus';

const square = (w: number, s: number, e: number, n: number) => ({
  type: 'Polygon',
  coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]],
});
const focus: Focus = {
  key: 'example', name: 'Example', own: 1, around: [2],
  border: square(14, 46, 14.2, 46.2), neighbours: [square(14.2, 46, 14.4, 46.2)], box: [14, 46, 14.2, 46.2],
};

test('a place belongs to the area, or to a neighbour when those are asked for too', () => {
  expect(lies(focus, { lon: 14.1, lat: 46.1 })).toBe(true);
  expect(lies(focus, { lon: 14.3, lat: 46.1 })).toBe(false);
  expect(lies(focus, { lon: 14.3, lat: 46.1 }, true)).toBe(true);
  expect(lies(focus, { lon: 15, lat: 46.1 }, true)).toBe(false);
  expect(lies(focus, { lon: null, lat: 46.1 }, true)).toBe(false);
});

test('a warning for a region is one for the area whose middle lies in it, not for one that it touches', () => {
  expect(warned(focus, square(13, 45, 16, 47))).toBe(true);
  expect(warned(focus, square(14.05, 46, 15, 47))).toBe(true);
  expect(warned(focus, square(14.15, 46, 15, 47))).toBe(false);
  expect(warned({ ...focus, wide: true }, square(14.15, 46, 15, 47))).toBe(true); // the neighbour's middle
  expect(warned(focus, null)).toBe(false);
});

test('a box becomes the corners that Leaflet takes', () => {
  expect(cornersOf(focus.box)).toEqual([[46, 14], [46.2, 14.2]]);
});

it('is about the neighbours only when they are switched on', () => {
  expect(partsOf(focus)).toEqual([focus.border]);
  expect(partsOf({ ...focus, wide: true })).toEqual([focus.border, ...focus.neighbours]);
});
