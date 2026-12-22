import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, test, vi } from 'vitest';

import { ANONYMOUS, renderApp, stubApi } from '../test/app';

// Leaflet draws nothing in a page without layout; the layers themselves are tested in vectorTiles.test.ts
vi.mock('../components/map/Leaflet', async (actual) => ({
  ...(await actual<typeof import('../components/map/Leaflet')>()),
  LeafletMap: () => <div data-testid="map" />,
}));

const type = (code: string, name: string, n: number, n_placed: number, sources: string[] = []) => ({
  code, name, geom_kind: 'point', critical: true, n, n_placed, sources,
});
const credit = (source: string, attribution: string) => ({ source, title: source, attribution, licence: null, licence_url: null });
const API = {
  'GET /api/v1/auth/me': { body: ANONYMOUS },
  'GET /api/v1/alerts': { body: { items: [], next: null, attribution: [] } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [], bands: [] } },
  'GET /api/v1/entities/types': {
    body: {
      items: [
        type('fire_station', 'Fire station', 912, 912, ['osm']),
        type('power_plant', 'Power plant', 23, 19, ['gurs_kgi']),
        type('charging_site', 'Charging site', 1536, 0),
        type('school', 'School', 0, 0),
      ],
      networks: [{ layer: 'roads', sources: ['gurs_kgi'] }, { layer: 'floods', sources: ['drsv_hidro'] }],
      attribution: [credit('osm', '© OpenStreetMap contributors'), credit('gurs_kgi', 'GURS'), credit('drsv_hidro', 'DRSV')],
    },
  },
  'GET /api/v1/entities': { body: { items: [{ entity_id: 5, type: 'fire_station', name: 'PGD Bled', geom_quality: 'approximate' }], next: null } },
  'GET /api/v1/entities/5': {
    body: {
      entity_id: 5, type: 'fire_station', name: 'PGD Bled', lon: 14.1, lat: 46.37, geom_quality: 'approximate', access_class: 'public',
      attrs: { origin: 'osm:n1', register: { kind: 'volunteer', source: 'osm' } }, xrefs: [], series: [],
      relations: [{ type: 'depends_on', direction: 'out', entity_id: 8, name: 'RTP Bled', entity_type: 'power_plant', weight: null }],
      attribution: [credit('osm', '© OpenStreetMap contributors')],
    },
  },
};

test('the map of objects counts every kind, says what has no place and what there is nothing of', async () => {
  localStorage.clear();
  stubApi(API);
  await renderApp('/objects');
  expect(await screen.findByText('931 objects on the map')).toBeInTheDocument(); // the main places are on at first
  expect(screen.getByText('without a position: 4')).toBeInTheDocument();
  expect(screen.getByRole('checkbox', { name: /Charging site/ })).toBeDisabled();
  expect(within(screen.getByRole('region', { name: 'Nothing to show yet' })).getByText('School')).toBeInTheDocument();
  // who is credited follows what is shown
  expect(screen.getByText(/OpenStreetMap contributors/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole('checkbox', { name: /Fire station/ }));
  expect(screen.getByText('19 objects on the map')).toBeInTheDocument();
  expect(screen.queryByText(/OpenStreetMap contributors/)).not.toBeInTheDocument();
  expect(JSON.parse(localStorage.getItem('soca-objects-on')!)).not.toContain('fire_station');
});

test('an object found by name opens with its facts and ties, and its kind is switched on', async () => {
  localStorage.setItem('soca-objects-on', '[]');
  stubApi(API);
  const { router } = await renderApp('/objects');
  await userEvent.type(await screen.findByRole('searchbox'), 'bled');
  await userEvent.click(await screen.findByRole('button', { name: /PGD Bled/ }));
  expect(router.state.location.search).toBe('?entity=5');
  const drawer = within(await screen.findByRole('complementary', { name: 'The chosen object' }));
  expect(await drawer.findByText('volunteer')).toBeInTheDocument();
  expect(drawer.getByRole('button', { name: /RTP Bled/ })).toBeInTheDocument();
  expect(drawer.getByRole('link', { name: 'Open its page' })).toHaveAttribute('href', '/entities/5');
  await waitFor(() => expect(screen.getByText('912 objects on the map')).toBeInTheDocument());
});

test('the lakes are on at first, and once for those who had chosen before; not where everything is off', async () => {
  const types = API['GET /api/v1/entities/types'].body;
  const items = [...types.items, type('water_body', 'Lake or pond', 266, 266, ['drsv_hidro'])];
  stubApi({ ...API, 'GET /api/v1/entities/types': { body: { ...types, items } } });
  const lakes = async () => {
    const page = await renderApp('/objects');
    const on = ((await screen.findByRole('checkbox', { name: /Lake or pond/ })) as HTMLInputElement).checked;
    return { on, page };
  };
  for (const [saved, on] of [[null, true], ['["fire_station"]', true], ['[]', false]] as const) {
    localStorage.clear();
    if (saved) localStorage.setItem('soca-objects-on', saved);
    const first = await lakes();
    expect(first.on).toBe(on);
    if (on) await userEvent.click(screen.getByRole('checkbox', { name: /Lake or pond/ }));
    first.page.unmount();
    const again = await lakes(); // switched off, they stay off
    expect(again.on).toBe(false);
    again.page.unmount();
  }
});

test('small plants and airfields came later too, and the panel says how few of the solar plants are here', async () => {
  const types = API['GET /api/v1/entities/types'].body;
  const items = [
    ...types.items,
    type('small_power_plant', 'Small power plant', 827, 827, ['osm', 'seng']),
    type('airfield', 'Airfield', 36, 36, ['osm']),
  ];
  stubApi({ ...API, 'GET /api/v1/entities/types': { body: { ...types, items } } });
  localStorage.clear();
  localStorage.setItem('soca-objects-on', '["fire_station"]');
  localStorage.setItem('soca-objects-lakes', '1');
  await renderApp('/objects');
  expect(await screen.findByRole('checkbox', { name: /Small power plant/ })).toBeChecked();
  expect(screen.getByRole('checkbox', { name: /Airfield/ })).toBeChecked();
  expect(screen.getByText(/about 1 in 90.*69,641/)).toBeInTheDocument();
  expect(JSON.parse(localStorage.getItem('soca-objects-on')!)).not.toContain('water_body');
});

test('the plants open into their kinds, each to be switched on and off, with one switch for all', async () => {
  const types = API['GET /api/v1/entities/types'].body;
  const kinds = (o: Record<string, number>) => Object.entries(o).map(([code, n]) => ({ code, n, n_placed: n }));
  const items = [
    { ...type('power_plant', 'Power plant', 32, 32), kinds: kinds({ hydro: 27, thermal: 3, pumped: 1, nuclear: 1 }) },
    { ...type('small_power_plant', 'Small power plant', 827, 827), kinds: kinds({ solar: 713, hydro: 92, wind: 22 }) },
  ];
  stubApi({
    ...API,
    'GET /api/v1/entities/types': { body: { ...types, items } },
    'GET /api/v1/entities': { body: { items: [{ entity_id: 7, type: 'power_plant', name: 'ČHE Avče', geom_quality: 'exact', plant_kind: 'pumped' }], next: null } },
  });
  localStorage.clear();
  const { unmount } = await renderApp('/objects');
  const all = await screen.findByRole('checkbox', { name: /Power plants/ });
  const box = (name: RegExp) => screen.getByRole('checkbox', { name });
  expect(screen.getByText('859 objects on the map')).toBeInTheDocument();
  expect(box(/^Hydro/).closest('label')).toHaveTextContent('Hydro119'); // large and small together
  expect(screen.queryByRole('checkbox', { name: /Other/ })).not.toBeInTheDocument(); // there is none
  await userEvent.click(box(/^Solar/));
  expect(screen.getByText('146 objects on the map')).toBeInTheDocument();
  expect(all).toBeChecked();
  expect((all as HTMLInputElement).indeterminate).toBe(true);
  await userEvent.type(screen.getByRole('searchbox'), 'avče');
  const found = await screen.findByRole('button', { name: /ČHE Avče/ });
  expect(found).toHaveTextContent('Pumped storage plant');
  expect(found.querySelector('[data-plant="pumped"]')).toBeInTheDocument();
  unmount();
  await renderApp('/objects'); // the choice is kept
  expect(await screen.findByRole('checkbox', { name: /^Solar/ })).not.toBeChecked();
  await userEvent.click(box(/^Wind/));
  for (const name of [/^Hydro/, /^Pumped/, /^Thermal/, /^Nuclear/]) await userEvent.click(box(name));
  expect(screen.getByText('0 objects on the map')).toBeInTheDocument();
  expect(box(/Power plants/)).not.toBeChecked();
  await userEvent.click(box(/Power plants/)); // all come back
  expect(screen.getByText('859 objects on the map')).toBeInTheDocument();
});

test('road sections say that only the main roads are drawn from afar', async () => {
  localStorage.setItem('soca-objects-on', '[]');
  const types = API['GET /api/v1/entities/types'].body;
  const items = [...types.items, type('road_segment', 'Road segment', 155377, 155377, ['nap'])];
  stubApi({ ...API, 'GET /api/v1/entities/types': { body: { ...types, items } } });
  await renderApp('/objects');
  const box = await screen.findByRole('checkbox', { name: /Road segment/ });
  expect(screen.queryByText(/Only the main roads/)).not.toBeInTheDocument();
  await userEvent.click(box);
  expect(screen.getByText(/Only the main roads/)).toBeInTheDocument();
});
