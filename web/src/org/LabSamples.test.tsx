// The laboratory samples of the rivers on the first page of a portal: with their day, and apart from the values of now.
import { screen, within } from '@testing-library/react';

import { person, renderApp, stubApi } from '../test/app';

const NOW = new Date().toISOString();
const SAMPLED = '2025-03-03T23:00:00Z'; // the midnight in Slovenia at which 4 March begins
const STAMPED_UTC = '2025-03-04T00:00:00Z'; // the same day as every other source stamps it
const square = { type: 'Polygon', coordinates: [[[14, 46], [14.2, 46], [14.2, 46.2], [14, 46.2], [14, 46]]] }; // prettier-ignore
const series = (series_id: number, quantity: string, last_value: number | null, more: object = {}) => ({
  series_id, source: 'example', quantity, quantity_name: `Name of ${quantity}`, variable: null, name: null, unit: 'mg/L', state: 'off', reason: 'irregular', last_ts: SAMPLED, last_value,
  flag: null, interval_s: null, late_after_s: null, silent_after_s: null, silent_since: null, share_30d: null, alerts: [], ...more,
}); // prettier-ignore
const station = (entity_id: number, name: string, kind: string, list: object[]) => ({
  entity_id, name, type: 'monitoring_station', kind, lon: 14.1, lat: 46.1, municipality_id: 1, state: 'off', last_ts: SAMPLED, silent_since: null,
  sources: [{ name: 'example', title: 'Example feed', publisher: 'Example owner', restricted: false }], series: list,
}); // prettier-ignore
const empty = { items: [], next: null, attribution: [] };
const table = (stations: object[]) => ({
  'GET /api/v1/auth/me': { body: person('viewer', { orgs: [{ slug: 'example', title: 'Example' }] }) },
  'GET /api/v1/news': { body: { unread: 0, items: [] } },
  'GET /api/v1/org/example': { body: { slug: 'example', title: 'Example', municipality: { entity_id: 1, name: 'Example' }, neighbours: [], bbox: [14, 46, 14.2, 46.2], bbox_around: [14, 46, 14.2, 46.2], border: square, dashboards: [], modules: [], emblem: null } },
  'GET /api/v1/org/example/sensors': { body: { at: NOW, area: 'own', totals: {}, alerts_shown: false, attribution: [], stations } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [] } },
  'GET /api/v1/quantities': { body: { items: [] } },
  'GET /api/v1/alerts': { body: empty },
  'GET /api/v1/forecasts/warnings': { body: empty },
  'GET /api/v1/events': { body: (r: Request) => (new URL(r.url).searchParams.get('format') === 'geojson' ? { type: 'FeatureCollection', features: [], attribution: [] } : empty) },
  'GET /api/v1/events/types': { body: { items: [] } },
  'GET /api/v1/sources': { body: { items: [], next: null } },
  'GET /api/v1/rivers/travel-times': { body: { step_minutes: 30, reckoned_at: NOW, attribution: [], items: [] } },
  'GET /api/v1/latest': { body: { truncated: false, attribution: [], items: [] } },
}); // prettier-ignore

test('a sample has its day, the main measurements first, and an earlier one its own day; it is not among the values of now', async () => {
  stubApi(table([
    station(5, 'River at the mill', 'water_quality', [
      series(50, 'water_sulfate', 14), series(51, 'water_bod5', 0.6, { flag: 'below_detection', last_ts: STAMPED_UTC }), series(52, 'water_oxygen', 11.2), series(53, 'water_ph', null),
      series(54, 'river_nitrate', 5.31, { last_ts: '2024-06-05T09:00:00Z' }),
    ]),
    station(6, 'Gauge', 'hydro', [series(60, 'water_level', 80, { last_ts: NOW, state: 'works' })]),
  ])); // prettier-ignore
  await renderApp('/org/example');
  const card = await screen.findByRole('region', { name: 'Laboratory samples of the rivers' });
  expect(within(card).getByText(/^last sample: 4 Mar 2025$/)).toBeVisible();
  const seen = within(card).getAllByRole('link', { hidden: true }).map((l) => l.getAttribute('href'));
  expect(seen).toEqual(['/org/example/entities/5', '/org/example/series/52', '/org/example/series/51', '/org/example/series/54', '/org/example/series/50']);
  expect(within(card).getByText('2 more measurements')).toBeVisible();
  expect(within(card).getByText(/5\.31 mg\/L/).closest('a')).toHaveTextContent(/2024/);
  expect(within(card).queryByText('Gauge')).toBeNull();
  expect(screen.getByRole('region', { name: 'Rivers and streams now' })).toHaveTextContent(/Gauge.*level 80 mg/); // no old sample among what is now
});

test('without samples there is no card', async () => {
  stubApi(table([station(6, 'Gauge', 'hydro', [series(60, 'water_oxygen', 11, { last_ts: NOW, state: 'works' })])]));
  await renderApp('/org/example');
  expect(await screen.findByRole('region', { name: 'Rivers and streams now' })).toBeVisible();
  expect(screen.queryByRole('region', { name: 'Laboratory samples of the rivers' })).toBeNull();
});
