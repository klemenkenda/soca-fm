// A measuring place and a series within the portal: they stand under its heading, and no link of theirs leads out of it.
import { screen, within } from '@testing-library/react';

import { person, renderApp, stubApi } from '../test/app';

const NOW = new Date().toISOString();
const square = { type: 'Polygon', coordinates: [[[14, 46], [14.2, 46], [14.2, 46.2], [14, 46.2], [14, 46]]] }; // prettier-ignore
const empty = { items: [], next: null, attribution: [] };
const SERIES = {
  series_id: 60, key: 'example:weir:ph', source: 'example', quantity: 'water_ph', variable: 'ph', name: 'Acidity', unit: '1', statistic: 'instant', period_s: null, time_label: 'instant', time_source: 'feed',
  kind: 'measured', official: false, access_class: 'public', entity_id: 5, place: 'Weir', first_ts: NOW, last_ts: NOW, n_obs: 3, latest: { ts: NOW, value: 8 },
}; // prettier-ignore
const TABLE = {
  'GET /api/v1/auth/me': { body: person('viewer', { orgs: [{ slug: 'example', title: 'Example' }] }) },
  'GET /api/v1/news': { body: { unread: 0, items: [] } },
  'GET /api/v1/org/example': { body: { slug: 'example', title: 'Example', municipality: { entity_id: 1, name: 'Example' }, neighbours: [], bbox: [14, 46, 14.2, 46.2], bbox_around: [14, 46, 14.2, 46.2], border: square, dashboards: [], modules: ['map'], emblem: null } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [] } },
  'GET /api/v1/quantities': { body: { items: [{ code: 'water_ph', name: 'pH', setting: 'river', unit: '1' }] } },
  'GET /api/v1/alerts': { body: empty },
  'GET /api/v1/events': { body: (r: Request) => (new URL(r.url).searchParams.get('format') === 'geojson' ? { type: 'FeatureCollection', features: [], attribution: [] } : empty) },
  'GET /api/v1/entities/5': { body: { entity_id: 5, name: 'Weir', type: 'monitoring_station', lon: 14.1, lat: 46.1, geom_quality: 'exact', attrs: {}, xrefs: [], relations: [{ type: 'located_on', direction: 'out', entity_id: 7, name: 'River' }], series: [SERIES], attribution: [] } },
  'GET /api/v1/series/60': { body: SERIES },
}; // prettier-ignore

const inPage = () => {
  const main = screen.getByRole('main');
  const menu = within(main).getByRole('navigation', { name: 'Pages: Example' });
  return within(main).getAllByRole('link').filter((l) => !menu.contains(l)).map((l) => l.getAttribute('href')!); // prettier-ignore
};

test('a place stands under the heading of the portal, and its links stay there', async () => {
  stubApi(TABLE);
  await renderApp('/org/example/entities/5');
  expect(await screen.findByRole('heading', { level: 2, name: 'Weir' })).toBeVisible();
  expect(screen.getAllByRole('heading', { level: 1 }).map((h) => h.textContent)).toEqual(['Example']);
  const links = inPage();
  expect(links).toEqual(expect.arrayContaining(['/org/example', '/org/example/entities/7', '/org/example/series/60', '/org/example/map?place=5']));
  expect(links.filter((href) => /^\/(entities|series|map|catalogue)/.test(href))).toEqual([]);
});

test('a series too; the name of its source is there without the way to the catalogue', async () => {
  stubApi(TABLE);
  await renderApp('/org/example/series/60');
  expect(await screen.findByRole('heading', { level: 2, name: 'Acidity' })).toBeVisible();
  const links = inPage();
  expect(links).toEqual(expect.arrayContaining(['/org/example', '/org/example/entities/5']));
  expect(links.filter((href) => /^\/(entities|series|map|catalogue)/.test(href))).toEqual([]);
  expect(screen.getAllByText('example').length).toBeGreaterThan(0);
});

test('the pages of the whole site are as they were', async () => {
  stubApi(TABLE);
  await renderApp('/entities/5');
  expect(await screen.findByRole('heading', { level: 1, name: 'Weir' })).toBeVisible();
  expect(screen.getByRole('link', { name: 'River' })).toHaveAttribute('href', '/entities/7');
  expect(within(screen.getByRole('main')).getByRole('link', { name: 'Catalogue' })).toHaveAttribute('href', '/catalogue');
});
