import { expect, test } from 'vitest';

import type { OfficialPage } from '../../api/queries';
import { officialOf } from '../board/official';
import { gather } from './useOfficial';

const warning = (id: number, type: string, severity: number, t_start: string, t_end: string, area: string) =>
  ({
    id,
    geometry: null,
    properties: { type, severity, t_start, t_end, lon: 14, lat: 46, first_seen: t_start, attrs: { area, office: 'x' } },
  }) as unknown as OfficialPage['features'][number];

test('the areas of one warning are one line; what is in force comes before what is announced', () => {
  const day = ['2026-12-21T05:00:00Z', '2026-12-21T23:00:00Z'] as const;
  const features = [
    warning(1, 'warning_wind', 3, '2026-12-22T00:00:00Z', '2026-12-22T12:00:00Z', 'Primorska'),
    warning(2, 'warning_flood', 1, ...day, 'Zgornja Sava'),
    warning(3, 'warning_flood', 1, ...day, 'Spodnja Drava'),
    warning(4, 'warning_snow', 2, ...day, 'Gorenjska'),
  ];
  const lines = gather(officialOf({ features, attribution: [] }, Date.parse('2026-12-21T15:00:00Z')));
  expect(lines.map((l) => [l[0]!.hazard, l.map((o) => o.attrs.area)])).toEqual([
    ['snow', ['Gorenjska']],
    ['flood', ['Zgornja Sava', 'Spodnja Drava']],
    ['wind', ['Primorska']],
  ]);
});
