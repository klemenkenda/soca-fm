import { centreOf, place, together, within, type Mark } from './marks';

const square = (x: number, y: number, d: number) => ({
  type: 'Polygon',
  coordinates: [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]],
});
const mark = (id: string, x: number, y: number, rank: Mark['rank']): Mark => ({ id, x, y, r: 12, rank, lines: ['Novo mesto'] });

test('events of a kind beside each other are one mark; other kinds and far ones are not', () => {
  const e = (x: number, kind: 'fire' | 'crash') => ({ x, y: 0, kind });
  expect(together([e(0, 'fire'), e(10, 'fire'), e(5, 'crash'), e(90, 'fire')]).map((m) => [m.kind, m.n])).toEqual([
    ['fire', 2],
    ['crash', 1],
    ['fire', 1],
  ]);
});

test('a name takes the side that is free; a risk gives way to what is live, a warning to nothing', () => {
  const placed = place(
    [mark('a', 500, 300, 'alert'), mark('b', 540, 300, 'event'), mark('c', 505, 305, 'risk'), mark('d', 990, 100, 'risk')],
    1000,
    650,
  );
  const side = (id: string) => placed.find((m) => m.id === id)?.side;
  expect(side('a')).toBe('left'); // an event stands to its right
  expect(side('b')).toBe('right');
  expect(side('c')).toBeUndefined();
  expect(side('d')).toBe('left'); // the edge of the map
  const crowd = Array.from({ length: 30 }, (_, i) => mark(`x${i}`, 500 + (i % 6) * 26, 300 + Math.floor(i / 6) * 26, 'alert'));
  expect(place(crowd, 1000, 650)).toHaveLength(30);
});

test('a place in an area, and the middle of the area', () => {
  const both = { type: 'MultiPolygon', coordinates: [square(14, 46, 0.1).coordinates, square(15, 46, 0.4).coordinates] };
  expect(within(15.2, 46.2, both)).toBe(true);
  expect(within(14.5, 46.2, both)).toBe(false);
  const [lon, lat] = centreOf(both)!;
  expect(lon).toBeCloseTo(15.2);
  expect(lat).toBeCloseTo(46.2);
});
