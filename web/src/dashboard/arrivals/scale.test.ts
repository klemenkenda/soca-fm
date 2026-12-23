import { expect, test } from 'vitest';

import { busiest, DAY, HOUR, instant, pace, pieces, piles, PITCH, steps, wall, within, type Unit } from './scale';

const at = (text: string) => Date.parse(text);
const START = at('2026-12-18T01:23:47Z');

test('the clock on the wall and back, over both changes of the clock', () => {
  expect(new Date(wall(at('2026-12-18T01:23:47Z'))).toISOString()).toBe('2026-12-18T02:23:47.000Z');
  for (const t of ['2026-12-18T01:23:47Z', '2027-03-28T00:59:00Z', '2027-03-28T01:01:00Z', '2027-07-01T12:00:00Z', '2027-10-31T03:00:00Z'])
    expect(instant(wall(at(t)))).toBe(at(t));
  const days = pieces(at('2027-03-27T12:00:00Z'), at('2027-03-29T12:00:00Z'), 'day');
  expect(days.map((d) => (d.to - d.from) / HOUR)).toEqual([24, 23, 24]);
});

test('pieces follow the calendar without holes', () => {
  for (const unit of ['10min', 'hour', '3h', '6h', '12h', 'day', 'week', 'month', 'quarter', 'year'] as Unit[]) {
    const span = unit === '10min' ? HOUR * 5 : unit === 'hour' ? DAY : 900 * DAY;
    const cut = pieces(START, START + span, unit);
    expect(cut[0]!.from).toBeLessThanOrEqual(START);
    expect(cut.at(-1)!.to).toBeGreaterThanOrEqual(START + span);
    cut.slice(1).forEach((p, i) => expect(p.from).toBe(cut[i]!.to));
  }
  expect(new Date(wall(pieces(START, START + DAY, 'week')[0]!.from)).getUTCDay()).toBe(1);
});

/** Made up: bursts and quiet times. */
function some(days: number, n: number) {
  let seed = 11;
  const r = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  return Array.from({ length: n }, (_, i) => ({ id: i, at: START + (r() < 0.5 ? Math.floor(r() * 12) * (days / 12) + r() / 4 : r() * days) * DAY }));
}

test.each([
  [5, 57, 1026],
  [5, 57, 330],
  [360, 300, 1026],
  [360, 300, 330],
  [1090, 560, 1026],
  [4000, 2000, 330],
])('over %i days %i sources on %i points: nobody is lost, none lie on each other', (days, n, width) => {
  const items = some(days, n);
  const { piles: found } = piles(items, START - HOUR, START + (days + 1) * DAY, width, 8);
  expect(found.flatMap((p) => p.items.map((i) => i.id)).sort((a, b) => a - b)).toEqual(items.map((i) => i.id));
  for (const p of found) if (!p.joined) expect(Math.ceil(p.items.length / 8) * PITCH).toBeLessThanOrEqual(Math.max(PITCH, p.wide));
  found.slice(1).forEach((p, i) => expect(p.x).toBeGreaterThanOrEqual(found[i]!.x + found[i]!.wide - 0.01));
});

test('many within minutes stand apart when there is room, else as one mark with a number', () => {
  const burst = Array.from({ length: 24 }, (_, i) => ({ at: START + i * 60_000 }));
  expect(piles(burst, START - HOUR, START + 5 * DAY, 1026, 8).piles.some((p) => p.joined)).toBe(false);
  const year = piles(burst, START - HOUR, START + 365 * DAY, 330, 8).piles;
  expect(year).toHaveLength(1);
  expect(year[0]!.joined).toBe(true);
  expect(piles(burst, START, START + HOUR, 1026, 8).piles.some((p) => p.joined)).toBe(false);
});

test('what is new, the busiest time and the steps of the zoom follow the span', () => {
  expect(pace(5 * DAY)).toEqual({ fresh: DAY, unit: 'day' });
  expect(pace(300 * DAY)).toEqual({ fresh: 7 * DAY, unit: 'week' });
  expect(pace(1000 * DAY)).toEqual({ fresh: 30 * DAY, unit: 'month' });
  expect(steps(5 * DAY)).toEqual(['day', 'hours']);
  expect(steps(1000 * DAY)).toEqual(['year', 'month', 'week', 'day', 'hours']);
  const top = busiest([START, START + HOUR, START + 3 * DAY], 'day')!;
  expect([top.n, new Date(top.from).toISOString()]).toEqual([2, '2026-12-17T23:00:00.000Z']);
  expect(busiest([], 'day')).toBeNull();
});

test('the part shown stays within the whole', () => {
  const whole = { from: 0, to: 10 * DAY };
  expect(within(-DAY, DAY, whole)).toEqual({ from: 0, to: 2 * DAY });
  expect(within(9 * DAY, 12 * DAY, whole)).toEqual({ from: 7 * DAY, to: 10 * DAY });
  expect(within(-DAY, 20 * DAY, whole)).toEqual(whole);
  expect(within(DAY, DAY, whole).to - DAY).toBe(HOUR / 2);
});
