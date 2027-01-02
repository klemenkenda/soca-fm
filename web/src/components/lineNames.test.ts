import { expect, test } from 'vitest';

import { placeNames } from './lineNames';

const AREA = { left: 64, right: 600, bottom: 230 };
const place = (lines: { y: number; width: number }[], area = AREA) => placeNames(lines, area, 11, 4);

/** No two names on top of each other. */
const apart = (lines: { y: number; width: number }[], at: ReturnType<typeof place>) =>
  at.every((a, i) =>
    at.every((b, k) => k <= i || Math.abs(a.top - b.top) >= 11 || a.right <= b.right - lines[k]!.width || b.right <= a.right - lines[i]!.width),
  );

test('a name stands over its line at the right edge, as long as it has the room', () => {
  expect(place([{ y: 50, width: 200 }, { y: 120, width: 180 }])).toEqual([{ right: 600, top: 35 }, { right: 600, top: 105 }]);
  expect(place([])).toEqual([]);
});

test('two limits close together: the name of the lower one goes below its line, in whatever order they come', () => {
  const [high, low] = [{ y: 20, width: 245 }, { y: 30, width: 228 }]; // 165 and 155 km/h at Kredarica
  expect(place([high, low])).toEqual([{ right: 600, top: 5 }, { right: 600, top: 34 }]);
  expect(place([low, high])).toEqual([{ right: 600, top: 34 }, { right: 600, top: 5 }]);
});

test('three and more close lines: no name covers another, one moves to the left', () => {
  for (const gap of [0, 1, 3, 6, 10, 14, 18]) {
    const lines = [0, 1, 2].map((i) => ({ y: 40 + i * gap, width: 150 }));
    const at = place(lines);
    expect(apart(lines, at), `${gap}`).toBe(true);
    expect(at.every((a) => a.right <= 600 && a.right - 150 >= 64 && a.top >= 0)).toBe(true);
  }
});

test('at the foot of the chart a name does not leave it, and without room it stands over its line', () => {
  expect(place([{ y: 215, width: 200 }, { y: 225, width: 200 }])[1]!.top).toBeLessThan(225);
  const narrow = { left: 64, right: 300, bottom: 230 };
  expect(place([{ y: 40, width: 400 }], narrow)).toEqual([{ right: 300, top: 25 }]);
});
