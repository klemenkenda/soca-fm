import { atEdge, meet, placeNames, spread, type Rect } from './layout';

test('cards never lie over each other or over the mark of another, and the least important goes', () => {
  const wants = Array.from({ length: 40 }, (_, i) => ({ key: String(i), x: 200 + (i % 4) * 12, y: 150 + Math.floor(i / 4) * 12, r: 6, w: 90, h: 40 }));
  const marks = wants.map(({ x, y }) => ({ x: x - 6, y: y - 6, w: 12, h: 12 }));
  const found = spread(wants, 400, 300, marks);
  const rects = [...found.values()];
  expect(found.has('0')).toBe(true);
  expect(rects.length).toBeLessThan(40);
  rects.forEach((a, i) => rects.slice(i + 1).forEach((b) => expect(meet(a, b)).toBe(false)));
  for (const r of rects) expect(r.x >= 0 && r.y >= 0 && r.x + r.w <= 400 && r.y + r.h <= 300).toBe(true);
});

test('a card finds room further off when all around its place is full', () => {
  const marks = Array.from({ length: 81 }, (_, i) => ({ x: 250 + (i % 9) * 12, y: 200 + Math.floor(i / 9) * 12, w: 12, h: 12 }));
  const found = spread([{ key: 'a', x: 304, y: 254, r: 6, w: 90, h: 40 }], 600, 500, marks);
  expect(found.has('a')).toBe(true);
  marks.forEach((m) => expect(meet(found.get('a')!, m)).toBe(false));
});

test('what lies outside stands at the edge and points inwards', () => {
  const west = atEdge([-500, 100], 400, 200, 20);
  expect(west.x).toBeCloseTo(20);
  expect(west.y).toBeCloseTo(100);
  expect(west.angle).toBeCloseTo(0);
  expect(atEdge([300, 120], 400, 200, 20)).toMatchObject({ x: 300, y: 120 });
});

test('a name without room is not written', () => {
  const taken: Rect[] = [{ x: 0, y: 0, w: 200, h: 100 }];
  expect(placeNames([{ text: 'Here', x: 100, y: 50, size: 12 }, { text: 'There', x: 300, y: 50, size: 12 }], 400, 100, taken).map((n) => n.text)).toEqual(['There']);
});
