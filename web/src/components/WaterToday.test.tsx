import { screen } from '@testing-library/react';

import { person, renderApp, stubApi } from '../test/app';

const latest = (hours: number, value: number) => ({ ts: new Date(Date.now() - hours * 3.6e6).toISOString(), value });
const show = async (hours: number | null) => {
  const one = (variable: string, value: number, i: number) => ({
    series_id: i, key: `k${i}`, variable, quantity: 'water_area', unit: 'km2', statistic: 'instant', kind: 'derived', source: 'arso_hydro',
    period_s: null, time_label: 'instant', latest: hours === null ? null : latest(hours, value),
  });
  stubApi({
    'GET /api/v1/auth/me': { body: person('analyst') },
    'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 1 } },
    'GET /api/v1/alerts': { body: { items: [], attribution: [] } },
    'GET /api/v1/quantities': { body: { items: [] } },
    'GET /api/v1/entities/5': {
      body: {
        entity_id: 5, name: 'Cerkniško jezero', type: 'water_body', geom_quality: 'exact',
        attrs: { water_today: true, largest_seen_m2: 17_170_000, register: { kind: 'intermittent' } },
        xrefs: [], relations: [], attribution: [],
        series: [{ ...one('area', 9.9, 9), period_s: 86_400 }, one('area', 13.93, 1), one('area_low', 10.72, 2), one('area_high', 15.14, 3)],
      },
    },
  });
  await renderApp('/entities/5');
  await screen.findByRole('heading', { name: 'Cerkniško jezero' });
};
const fact = (term: string) => screen.queryByText(term, { selector: 'dt' })?.nextElementSibling?.textContent;

test('the area now comes with its range and says that it is calculated', async () => {
  await show(1);
  expect(fact('Area now')).toMatch(/^about 13\.9 km² \(between 10\.7 km² and 15\.1 km²\)/);
  expect(fact('Area now')).toMatch(/not measured/);
  expect(fact('Area now')).toMatch(/January 2025/);
  expect(fact('Kind of water')).toBe('intermittent lake');
  expect(fact('Largest extent')).toMatch(/^17\.2 km²/);
});

test('an old level gives no area for now', async () => {
  await show(30);
  expect(fact('Area now')).toMatch(/^Not known: the newest level is from .* ago/);
});

test('without a value it says so', async () => {
  await show(null);
  expect(fact('Area now')).toMatch(/^Not known at this level/);
});
