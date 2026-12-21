import { expect, test } from 'vitest';

import { gather } from './useOfficial';

const NOW = Date.parse('2026-12-21T15:00:00Z');
const event = (event_id: number, type: string, severity: number, t_start: string, t_end: string | null, area: string) =>
  ({ event_id, type, severity, t_start, t_end, attrs: { area } }) as unknown as Parameters<typeof gather>[0][number];

test('areas of one warning are one line; over, green and other events are left out; in force and severe first', () => {
  const day = ['2026-12-21T05:00:00Z', '2026-12-21T23:00:00Z'] as const;
  const found = gather(
    [
      event(1, 'warning_wind', 3, '2026-12-22T00:00:00Z', '2026-12-22T12:00:00Z', 'Primorska'),
      event(2, 'warning_flood', 1, ...day, 'Zgornja Sava'),
      event(3, 'warning_flood', 1, ...day, 'Spodnja Drava'),
      event(4, 'warning_snow', 2, ...day, 'Gorenjska'),
      event(5, 'warning_rain', 0, ...day, 'green'),
      event(6, 'warning_rain', 2, '2026-12-20T05:00:00Z', '2026-12-21T14:59:00Z', 'over'),
      event(7, 'intervention_fire', 2, ...day, 'not a warning'),
    ],
    NOW,
  );
  expect(found.map((w) => [w.type, w.ahead, w.events.map((e) => e.attrs.area)])).toEqual([
    ['warning_snow', false, ['Gorenjska']],
    ['warning_flood', false, ['Zgornja Sava', 'Spodnja Drava']],
    ['warning_wind', true, ['Primorska']],
  ]);
});
