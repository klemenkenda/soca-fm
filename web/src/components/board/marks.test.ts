import type { Alert } from '../../api/queries';
import { byUrgency, isUrgent } from './live';
import { centreOf, isPastIntervention, giveWay, place, together, within, type Mark } from './marks';

const square = (x: number, y: number, d: number) => ({
  type: 'Polygon',
  coordinates: [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]],
});
const mark = (id: string, x: number, y: number, rank: Mark['rank']): Mark => ({ id, x, y, r: 12, rank, lines: ['Novo mesto'] });

test('an intervention of the 112 is on the board for six hours; other events are not judged by that', () => {
  const now = Date.parse('2026-12-22T12:00:00Z');
  const past = (type: string, t_start: string) => isPastIntervention({ type, t_start }, now);
  expect(past('intervention_fire', '2026-12-22T06:01:00Z')).toBe(false);
  expect(past('intervention_fire', '2026-12-22T06:00:00Z')).toBe(true);
  expect(past('earthquake', '2026-12-21T13:00:00Z')).toBe(false);
  expect(past('closure', '2026-12-21T13:00:00Z')).toBe(false);
});

test('events of a kind beside each other are one mark; other kinds and far ones are not', () => {
  const e = (x: number, kind: 'fire' | 'crash') => ({ id: x + 1, x, y: 0, kind, fresh: x === 10 });
  const marks = together([e(0, 'fire'), e(10, 'fire'), e(5, 'crash'), e(90, 'fire')]);
  expect(marks.map((m) => [m.kind, m.ids.length, m.fresh])).toEqual([
    ['fire', 2, true], // new, because one of the two is
    ['crash', 1, false],
    ['fire', 1, false],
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
  const many = place([{ ...crowd[14]!, must: true }, ...crowd.filter((_, i) => i !== 14)], 1000, 650);
  expect(many).toHaveLength(30); // in a great flood every warning keeps its mark, but not every one its name
  expect(many[0]!.side).not.toBeNull(); // an alarm does
  expect(many.filter((m) => m.side).length).toBeLessThan(30);
});

test('where many warnings stand close, a name is cut to its first line or given up before it lies on another', () => {
  const two = (id: string, x: number, y: number, more: Partial<Mark> = {}): Mark => ({ id, x, y, r: 16, rank: 'alert', lines: ['Spodnji Mlin', 'gusts up to 82 km/h'], ...more });
  const placed = place([two('o', 500, 300, { rank: 'official' }), two('a', 455, 290, { must: true }), two('b', 545, 290), two('c', 500, 345), two('d', 500, 255), two('e', 455, 330)], 1000, 650);
  const box = (m: (typeof placed)[number]) => {
    const [w, h] = [(m.short ? 12 : 19) * 7, (m.short ? 1 : 2) * 14];
    const x = m.side === 'right' ? m.x + 20 : m.side === 'left' ? m.x - 20 - w : m.x - w / 2;
    const y = m.side === 'below' ? m.y + 20 : m.side === 'above' ? m.y - 20 - h : m.y - h / 2;
    return [x, y, x + w, y + h] as const;
  };
  const named = placed.filter((m) => m.side);
  expect(named.map((m) => m.id)).toEqual(expect.arrayContaining(['o', 'a']));
  expect(placed.some((m) => m.short)).toBe(true);
  for (const a of named)
    for (const b of named) {
      const [p, q] = [box(a), box(b)];
      // ARSO's name has to lie somewhere; all others keep off each other
      if (a.id < b.id && a.id !== 'o' && b.id !== 'o') expect(p[0] < q[2] && q[0] < p[2] && p[1] < q[3] && q[1] < p[3], `${a.id} on ${b.id}`).toBe(false);
    }
});

test('a warning among events keeps its name alone rather than cover the icon of one', () => {
  const river: Mark = { id: 'a', x: 500, y: 300, r: 16, rank: 'alert', lines: ['Mlin', 'over 173 m³/s, probability 62 %'] };
  const fire = (id: string, x: number, y: number): Mark => ({ id, x, y, r: 11, rank: 'event', lines: ['fire'] });
  // the long line meets a fire on every side; beside the icon there is room for the name
  const placed = place([river, fire('e1', 600, 300), fire('e2', 400, 300), fire('e3', 530, 345), fire('e4', 470, 262)], 1000, 650)[0]!;
  expect([placed.side, placed.short]).toEqual(['right', true]);
});

test('a name that has to lie somewhere stays within the map, also where the edge would be the emptiest side', () => {
  // an alarm at the right edge, with warnings on its three other sides
  const near = (id: string, x: number, y: number): Mark => ({ id, x, y, r: 16, rank: 'alert', lines: ['Ob robu'] });
  const around = [near('l', 935, 300), near('u', 975, 265), near('d', 975, 335)];
  const side = (x: number, y: number, others: Mark[]) => place([{ ...near('a', x, y), must: true }, ...others], 1000, 650)[0]!.side;
  expect(side(985, 300, around)).toBe('left'); // above and below it would be cut off too
  expect(side(15, 300, around.map((m) => ({ ...m, x: 1000 - m.x })))).toBe('right');
  // in a corner that is narrower than the name on every side: the side that loses least
  const tight = place([{ ...near('a', 15, 20), must: true, lines: ['x'.repeat(40)] }, near('b', 60, 20)], 200, 300)[0]!;
  expect(tight.side).toBe('right');
});

test('a place in an area, and the middle of the area', () => {
  const both = { type: 'MultiPolygon', coordinates: [square(14, 46, 0.1).coordinates, square(15, 46, 0.4).coordinates] };
  expect(within(15.2, 46.2, both)).toBe(true);
  expect(within(14.5, 46.2, both)).toBe(false);
  const [lon, lat] = centreOf(both)!;
  expect(lon).toBeCloseTo(15.2);
  expect(lat).toBeCloseTo(46.2);
});

test('radiation comes first, then alarms, then the newest', () => {
  const alert = (alert_id: number, quantity: string, level: string, opened_at = '2026-12-21T06:00:00Z') =>
    ({ alert_id, quantity, level, opened_at, class: 'hazard', rule: 'x', subject: 'series:1' }) as Alert;
  const items = [
    alert(1, 'discharge', 'warning'),
    alert(2, 'discharge', 'alarm'),
    alert(3, 'dose_rate', 'warning'),
    alert(4, 'dose_rate', 'alarm'),
    alert(5, 'pm10', 'warning', '2026-12-21T08:00:00Z'),
  ];
  expect(items.sort(byUrgency).map((a) => a.alert_id)).toEqual([4, 3, 2, 5, 1]);
  expect(isUrgent(alert(6, 'dose_rate', 'info'))).toBe(false);
});

test('a calm mark gives way to icons and names, and is never lost', () => {
  const fire = place([{ id: 'e1', x: 500, y: 300, r: 11, rank: 'event', lines: ['fire'] }], 1000, 650);
  const calm = (id: string, x: number, y: number) => ({ id, x, y, r: 7, rank: 'calm' as const, lines: ['planned'] });
  const [near, far] = giveWay([calm('c1', 503, 300), calm('c2', 100, 100)], fire, 1000, 650);
  expect(Math.hypot(near!.x - 500, near!.y - 300)).toBeGreaterThanOrEqual(18); // off the icon
  expect(near!.side).toBeNull(); // without a name
  expect([far!.x, far!.y]).toEqual([100, 100]);
  expect(giveWay(Array.from({ length: 40 }, (_, i) => calm(`c${i}`, 503, 300)), fire, 1000, 650)).toHaveLength(40);
});
