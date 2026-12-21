import type { OfficialPage } from '../../api/queries';
import { areaOf, byArea, freeSpot, hazardOf, officialOf, wordsOf } from './official';

const NOW = Date.parse('2026-12-21T12:00:00Z');
const warning = (id: number, type: string, severity: number, t_start: string, t_end: string, attrs: object = {}) =>
  ({
    id,
    geometry: { type: 'Polygon', coordinates: [[[14, 46], [15, 46], [15, 47], [14, 47], [14, 46]]] },
    properties: { type, severity, t_start, t_end, lon: 14.5, lat: 46.5, first_seen: '2026-12-21T07:00:00Z', attrs: { office: 'weather', area: 'severozahod', area_en: 'North-West', ...attrs } },
  }) as unknown as OfficialPage['features'][number];
const read = (...features: OfficialPage['features']) => officialOf({ features, attribution: [] }, NOW);

test('the worst comes first, then what is in force; what has ended is gone', () => {
  const items = read(
    warning(1, 'warning_wind', 1, '2026-12-21T06:00:00Z', '2026-12-21T11:59:00Z'),
    warning(2, 'warning_rain', 1, '2026-12-22T06:00:00Z', '2026-12-22T20:00:00Z'),
    warning(3, 'warning_avalanche', 1, '2026-12-21T06:00:00Z', '2026-12-21T22:00:00Z'),
    warning(4, 'warning_flood', 3, '2026-12-22T00:00:00Z', '2026-12-22T22:00:00Z', { office: 'waters', area: 'Soča' }),
  );
  expect(items.map((o) => [o.id, o.announced])).toEqual([[4, true], [3, false], [2, true]]);
  expect(byArea(items).map((g) => g.map((o) => o.id))).toEqual([[4], [3, 2]]);
  // tomorrow's red does not hide today's yellow
  const both = read(
    warning(5, 'warning_wind', 3, '2026-12-22T00:00:00Z', '2026-12-22T22:00:00Z'),
    warning(6, 'warning_snow', 1, '2026-12-21T06:00:00Z', '2026-12-21T22:00:00Z', { issued: '2026-12-21T11:30:00Z' }),
  );
  expect(byArea(both).map((g) => g.map((o) => [o.id, o.fresh]))).toEqual([[[6, true], [5, false]]]);
  expect(hazardOf('warning_ashes')).toBe('other');
});

test("the office's words, in the other language where it wrote none in this one", () => {
  const [o] = read(warning(1, 'warning_flood', 2, '2026-12-21T06:00:00Z', '2026-12-21T22:00:00Z', { headline_en: 'Moderate flood' }));
  expect(wordsOf(o!, 'headline', 'sl')).toEqual({ text: 'Moderate flood', other: true });
  expect(wordsOf(o!, 'headline', 'en')).toEqual({ text: 'Moderate flood', other: false });
  expect(wordsOf(o!, 'text', 'sl')).toEqual({ text: '', other: false });
  expect([areaOf(o!, 'sl'), areaOf(o!, 'en')]).toEqual(['Severozahod', 'North-West']);
});

test('an icon moves aside for another, but stays in its area', () => {
  const other = { x: 100, y: 100, r: 17 };
  expect(freeSpot({ x: 200, y: 100 }, 15, [other], () => true)).toEqual({ x: 200, y: 100 });
  const p = freeSpot({ x: 102, y: 100 }, 15, [other], (q) => q.x < 102);
  expect(p.x).toBeLessThan(102);
  expect(Math.hypot(p.x - 100, p.y - 100)).toBeGreaterThanOrEqual(35);
  expect(freeSpot({ x: 102, y: 100 }, 15, [other], () => false)).toEqual({ x: 102, y: 100 }); // no room: on top of it
});
