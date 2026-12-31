// The cards of the water and of the town sensors: which value of a place they show, in which order, and when there is none.
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { person, renderApp, stubApi } from '../test/app';
import type { OrgStation } from './api';
import { valuesOf } from './LocalSensors';

const NOW = new Date().toISOString();
const BEFORE = new Date(Date.now() - 30 * 3600_000).toISOString();
const square = (x: number) => ({ type: 'Polygon', coordinates: [[[x, 46], [x + 0.2, 46], [x + 0.2, 46.2], [x, 46.2], [x, 46]]] });
const series = (series_id: number, quantity: string, last_value: number | null, unit: string, more: object = {}) => ({
  series_id, source: 'example', quantity, quantity_name: quantity, variable: null, name: null, unit, state: 'works', reason: null, last_ts: NOW, last_value,
  flag: null, interval_s: 600, late_after_s: 3000, silent_after_s: 23400, silent_since: null, share_30d: 1, alerts: [], ...more,
}); // prettier-ignore
const station = (entity_id: number, name: string, municipality_id: number, list: object[], more: object = {}) => ({
  entity_id, name, type: 'monitoring_station', kind: 'hydro', lon: 14.1, lat: 46.1, municipality_id, state: 'works', last_ts: NOW, silent_since: null,
  sources: [{ name: 'example', title: 'Example feed', publisher: 'Example owner', restricted: true }], series: list, ...more,
}); // prettier-ignore
const empty = { items: [], next: null, attribution: [] };
const table = (stations: object[]) => ({
  'GET /api/v1/auth/me': { body: person('viewer', { orgs: [{ slug: 'example', title: 'Example' }] }) },
  'GET /api/v1/news': { body: { unread: 0, items: [] } },
  'GET /api/v1/org/example': { body: { slug: 'example', title: 'Example', municipality: { entity_id: 1, name: 'Example' }, neighbours: [{ entity_id: 2, name: 'Next', border: square(14.2) }], bbox: [14, 46, 14.2, 46.2], bbox_around: [14, 46, 14.4, 46.2], border: square(14), dashboards: [], modules: [], emblem: null } },
  'GET /api/v1/org/example/sensors': { body: { at: NOW, area: 'around', totals: {}, alerts_shown: false, attribution: [], stations } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [{ entity_id: 2, name: 'Next', geometry: square(14.2) }], rivers: [] } },
  'GET /api/v1/quantities': { body: { items: [] } },
  'GET /api/v1/alerts': { body: empty },
  'GET /api/v1/forecasts/warnings': { body: empty },
  'GET /api/v1/events': { body: (r: Request) => (new URL(r.url).searchParams.get('format') === 'geojson' ? { type: 'FeatureCollection', features: [], attribution: [] } : empty) },
  'GET /api/v1/events/types': { body: { items: [] } },
  'GET /api/v1/sources': { body: { items: [], next: null } },
  'GET /api/v1/rivers/travel-times': { body: { step_minutes: 30, reckoned_at: NOW, attribution: [], items: [] } },
  'GET /api/v1/latest': { body: { truncated: false, attribution: [], items: [] } },
}); // prettier-ignore

test('the water of the own rivers comes first, each value a link, and a well is no river', async () => {
  stubApi(table([
    station(5, 'Weir beside', 2, [series(50, 'water_temperature', 4.26, 'Cel')]),
    station(6, 'Weir here', 1, [series(60, 'water_redox', 210, 'mV', { last_ts: BEFORE, state: 'silent' }), series(61, 'water_ph', 8.04, '1'), series(62, 'water_oxygen', 12, 'mg/L')]),
    station(7, 'Well', 1, [series(70, 'water_temperature', 10, 'Cel')], { kind: 'groundwater' }),
    station(8, 'Square', 1, [series(80, 'noise_level', 51, 'dB{A}', { variable: 'noise_night', interval_s: 86400, last_ts: '2026-12-29T00:00:00Z' }), series(81, 'noise_level', 57, 'dB{A}', { variable: 'noise_den', interval_s: 86400, last_ts: '2026-12-29T00:00:00Z' })]),
  ])); // prettier-ignore
  await renderApp('/org/example');
  expect(await screen.findByRole('region', { name: 'Rivers and streams now' })).not.toHaveTextContent('Weir beside');
  await userEvent.click(screen.getByRole('checkbox', { name: 'With the neighbouring municipalities' }));
  await screen.findByRole('link', { name: 'Weir beside' });
  const water = screen.getByRole('region', { name: 'Rivers and streams now' });
  const links = within(water).getAllByRole('link').map((l) => [l.textContent, l.getAttribute('href')]);
  expect(links).toEqual([
    ['Weir here', '/org/example/entities/6'],
    [expect.stringMatching(/^oxygen 12 mg\/L/), '/org/example/series/62'],
    [expect.stringMatching(/^pH 8/), '/org/example/series/61'],
    [expect.stringMatching(/^redox 210 mV 30 hours ago/), '/org/example/series/60'],
    ['Weir beside', '/org/example/entities/5'],
    [expect.stringMatching(/^temperature 4\.3 °C/), '/org/example/series/50'],
  ]);
  expect(within(water).getByText(/not an official assessment\. Some of them are not public\./)).toBeVisible();
  const town = screen.getByRole('region', { name: 'Temperature, humidity and noise' });
  expect(within(town).getByRole('link', { name: /^noise at night 51/ })).toBeVisible();
  expect(within(town).getByRole('link', { name: /^noise, whole day 57/ })).toBeVisible();
  expect(within(town).getByText('29 Dec 2026')).toBeVisible(); // of a day: no hour
});

test('a level from a file is told with its date and as not live, and has no place on the map', async () => {
  const handed = (id: number, name: string, municipality_id = 1) =>
    station(id, name, municipality_id, [series(id * 10, 'water_level', 55, 'cm', { state: 'off', reason: 'archive', live: false })], { state: 'off', lon: null, lat: null, river: 'Brook' });
  const table_ = table([
    handed(8, 'Mill'), handed(9, 'Bridge'), handed(10, 'Beside', 2), station(5, 'Weir', 1, [series(50, 'water_level', 70, 'cm')]),
    station(6, 'Sample', 1, [series(60, 'water_oxygen', 9, 'mg/L', { state: 'off', reason: 'ended', last_ts: BEFORE })]),
  ]); // prettier-ignore
  (table_['GET /api/v1/org/example'].body as { modules: string[] }).modules = ['map'];
  stubApi(table_);
  await renderApp('/org/example');
  const water = await screen.findByRole('region', { name: 'Rivers and streams now' });
  expect(await within(water).findAllByText(/20\d\d.*, from a file, not live$/)).toHaveLength(2); // new, and still with its date
  expect(within(water).getAllByText('Brook')).toHaveLength(2);
  expect(within(water).getAllByRole('link', { name: 'level 55 cm' })[0]).toHaveAttribute('data-old');
  expect(within(water).getByRole('link', { name: 'level 70 cm' })).not.toHaveAttribute('data-old');
  expect(water).not.toHaveTextContent('Sample');
  const line = screen.getByText(/^Position not known, so not on the map:/);
  expect(line).toHaveTextContent('Position not known, so not on the map: Bridge, Mill');
  expect(within(line).getByRole('link', { name: 'Mill' })).toHaveAttribute('href', '/org/example/entities/8');
});

test('no gauge: the card of the rivers says so; no sensor in the town: no card', async () => {
  stubApi(table([station(7, 'Dust', 1, [series(70, 'pm10', 12, 'ug/m3')])]));
  await renderApp('/org/example');
  expect(await screen.findByText('None. Every station here that we follow is reporting.')).toBeVisible();
  expect(screen.getByRole('region', { name: 'Rivers and streams now' })).toHaveTextContent('No gauge has reported here.');
  expect(screen.queryByRole('region', { name: 'Temperature, humidity and noise' })).toBeNull();
});

test('of several series the newest counts, then the one that comes more often; an old sample does not', () => {
  const place = station(1, 'Weir', 1, [
    series(1, 'water_temperature', 4, 'Cel', { last_ts: BEFORE }),
    series(2, 'water_temperature', 5, 'Cel', { interval_s: 3600 }),
    series(3, 'water_temperature', 6, 'Cel', { interval_s: 600 }),
    series(4, 'water_oxygen', 9, 'mg/L', { state: 'off', reason: 'ended', last_ts: BEFORE }),
  ]);
  expect(valuesOf(place as unknown as OrgStation, { water_oxygen: 1, water_temperature: 1 }).map((s) => s.series_id)).toEqual([3]);
});
