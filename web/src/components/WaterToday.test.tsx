import { screen } from '@testing-library/react';

import { person, renderApp, stubApi } from '../test/app';

const show = async (hours: number, water: object) => {
  stubApi({
    'GET /api/v1/auth/me': { body: person('analyst') },
    'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 1 } },
    'GET /api/v1/alerts': { body: { items: [], attribution: [] } },
    'GET /api/v1/quantities': { body: { items: [] } },
    'GET /api/v1/entities/5': {
      body: {
        entity_id: 5, name: 'Cerkniško jezero', type: 'water_body', geom_quality: 'exact',
        attrs: { water_today: true, register: { kind: 'intermittent' } }, xrefs: [], relations: [], series: [], attribution: [],
      },
    },
    'GET /api/v1/entities/5/water': {
      body: {
        level_cm: 342, ts: new Date(Date.now() - hours * 3.6e6).toISOString(), area_m2: null, low_m2: null, high_m2: null, why_not: null,
        top_cm: 480, outline: null, outline_from_cm: 250, largest_m2: 17_170_000, images: { n: 54, first: '2018-04-21', last: '2026-12-12' }, attribution: [], ...water,
      },
    },
  });
  await renderApp('/entities/5');
  await screen.findByText('Area now');
};
const fact = (term: string) => screen.queryByText(term, { selector: 'dt' })?.nextElementSibling?.textContent;

test('the area now comes with its range, says that it is calculated, and from what', async () => {
  await show(1, { area_m2: 13_940_000, low_m2: 11_100_000, high_m2: 15_340_000 });
  expect(fact('Area now')).toMatch(/^About 13\.9 km² \(between 11\.1 km² and 15\.3 km²\)/);
  expect(fact('Area now')).toMatch(/not measured/);
  expect(fact('Area now')).toMatch(/54 satellite images.*December 2026.*used for the range too/);
  expect(fact('Area now')).toMatch(/Probably too low: a map by ZRC SAZU/);
  expect(fact('Area now')).toMatch(/January 2025/);
  expect(fact('Kind of water')).toBe('intermittent lake');
  expect(fact('Largest extent')).toMatch(/^17\.2 km²/);
});

test('without an area it says why', async () => {
  await show(30, { why_not: 'old' });
  expect(fact('Area now')).toMatch(/^Not known now: the newest level at Dolenje Jezero is from .* ago/);
});

test('a level higher than on any image gives no area', async () => {
  await show(1, { why_not: 'too_high', level_cm: 512 });
  expect(fact('Area now')).toMatch(/^Not known: the level at Dolenje Jezero is 512 cm, higher than on any .*480 cm/);
});

test('the page leads to the lake on the map and to its dashboard', async () => {
  await show(1, { area_m2: 13_940_000, low_m2: 11_100_000, high_m2: 15_340_000 });
  expect(screen.getByRole('link', { name: 'Show it on the map' })).toHaveAttribute('href', '/objects?entity=5');
  expect(screen.getByRole('link', { name: /the lake through time/ })).toHaveAttribute('href', '/dashboards/lake-cerknica');
});
