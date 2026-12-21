import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { roundPeople } from '../components/exposure/choice';
import { ANONYMOUS, person, renderApp, stubApi } from '../test/app';

const row = (id: number, name: string, people: number, n: number) => ({
  subject: null, category: null, municipality_id: id, municipality: name, n, n_all: 1000, people, people_all: 5000,
  area_m2: 1, area_all_m2: 1,
});
const DASHBOARD = {
  slug: 'exposure', title: 'Exposure', title_en: 'Exposure', title_sl: 'Ogroženost', access_class: 'internal', version: 1,
  updated_at: '2026-12-21T06:00:00Z', may_edit: false,
  spec: {
    layout: [
      { id: 'r', x: 0, y: 0, w: 5, h: 5 },
      { id: 'b', x: 5, y: 0, w: 7, h: 5 },
    ],
    filters: { period: '7d', hazard: 'flood' },
    widgets: { r: { type: 'exposure_ranking', top: 5 }, b: { type: 'exposure_buildings', top: 5 } },
  },
};
const BUILDING = { building_id: 77, lon: 15.2, lat: 46.2, use: 'education', area_m2: 900, floors: 2, dwellings: null, built: 1970, worst: 'Q10' };
const table = (me: object) => ({
  'GET /api/v1/auth/me': { body: me },
  'GET /api/v1/quantities': { body: { items: [] } },
  'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 1 } },
  'GET /api/v1/alerts': { body: { items: [], attribution: [] } },
  'GET /api/v1/dashboards/exposure': { body: DASHBOARD },
  // the same answer for the zone and for the map's reach: Nikjer is on neither
  'GET /api/v1/exposure': {
    body: { hazard: 'flood', scenario: 'Q100', people_are: 'estimate', attribution: [], items: [row(1, 'Celje', 12345, 500), row(2, 'Nikjer', 0, 0)] },
  },
  'GET /api/v1/exposure/buildings': {
    body: { hazard: 'flood', scenario: 'Q100', municipality_id: 1, total: 1, items: [BUILDING], attribution: [] },
  },
});

test('an admin chooses a municipality and sees its buildings', async () => {
  const calls = stubApi(table(person('admin', { sees_everything: true })));
  await renderApp('/dashboards/exposure');
  const celje = await screen.findByRole('button', { name: 'Celje' }, { timeout: 10_000 });
  expect(within(celje.closest('tr')!).getByText('12,000')).toBeInTheDocument(); // an estimate, rounded
  expect(screen.queryByText('Nikjer')).not.toBeInTheDocument();
  expect(screen.getByText(/Choose a municipality/)).toBeInTheDocument();
  await userEvent.setup().click(celje);
  expect(await screen.findByRole('button', { name: 'Schools and kindergartens' })).toBeInTheDocument();
  expect(calls.some((c) => c.url.includes('/exposure/buildings') && c.url.includes('municipality=1'))).toBe(true);
});

test('nobody else asks for single buildings', async () => {
  for (const me of [ANONYMOUS, person('operator')]) {
    const calls = stubApi(table(me));
    const { unmount } = await renderApp('/dashboards/exposure?municipality=1');
    expect(await screen.findByText('Single buildings are shown to admins only.', {}, { timeout: 10_000 })).toBeInTheDocument();
    await screen.findByRole('button', { name: 'Celje' });
    expect(calls.some((c) => c.url.includes('/exposure/buildings'))).toBe(false);
    unmount();
  }
});

test('residents to two figures', () => {
  expect([7, 84, 12345, 78012].map(roundPeople)).toEqual([7, 84, 12000, 78000]);
});
