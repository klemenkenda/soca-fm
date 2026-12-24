import { screen, within } from '@testing-library/react';

import { ANONYMOUS, person, renderApp, stubApi } from '../test/app';

const series = (id: number, source: string, quantity: string, variable: string, ts: string) => ({
  series_id: id, key: variable, source, quantity, variable, name: variable, unit: 'cm/s', statistic: 'mean', period_s: 1800, time_label: 'instant',
  kind: 'measured', access_class: 'restricted', last_ts: ts, latest: { ts, value: 7 },
});
const quantity = (code: string, name: string, setting: string) => ({ code, name, setting, unit: 'cm/s' });
const place = (items: object[]) => ({
  'GET /api/v1/auth/me': { body: person('analyst') },
  'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 1 } },
  'GET /api/v1/alerts': { body: { items: [], attribution: [] } },
  'GET /api/v1/quantities': {
    body: { items: [quantity('air_temperature', 'Air temperature', 'air'), quantity('sea_current_velocity', 'Sea current velocity', 'sea'), quantity('salinity', 'Salinity', 'sea')] },
  },
  'GET /api/v1/entities/5': {
    body: { entity_id: 5, name: 'OB Piran (NIB)', type: 'buoy', geom_quality: 'exact', attrs: {}, xrefs: [], relations: [], series: items, attribution: [] },
  },
});
const NOW = '2026-12-22T17:00:00Z';
const OLD = '2026-09-27T15:30:00Z';

test('a long list of one quantity stands behind one line, air and sea apart, with the way to the dashboard', async () => {
  const currents = Array.from({ length: 42 }, (_, i) => series(100 + i, 'nib_buoy', 'sea_current_velocity', `current ${i}`, OLD));
  stubApi(place([...currents, series(1, 'nib_buoy', 'air_temperature', 'air', OLD), series(2, 'nib_buoy', 'salinity', 'salt', NOW)]));
  await renderApp('/entities/5');
  const line = await screen.findByText(/42 series\. The newest value is of 27 Sep/);
  expect(line.closest('details')).not.toHaveAttribute('open');
  expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual([
    'In the air', 'Air temperature', 'In the sea', 'Salinity', 'Sea current velocity',
  ]);
  expect(screen.getByRole('link', { name: /See it as a picture/ })).toHaveAttribute('href', '/dashboards/buoy-vida');
  // the chart that is open is of what still reports
  const salt = screen.getByRole('heading', { name: 'Salinity' }).closest('div')!.parentElement!;
  expect(within(salt).getByRole('button', { name: 'Chart' })).toHaveAttribute('aria-pressed', 'true');
});

test('an ordinary place has neither headings nor folds nor a dashboard', async () => {
  stubApi(place([series(2, 'arso_live', 'salinity', 'salt', NOW)]));
  await renderApp('/entities/5');
  expect(await screen.findByRole('heading', { name: 'Salinity' })).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'In the sea' })).not.toBeInTheDocument();
  expect(document.querySelector('details')).toBeNull();
  expect(screen.queryByRole('link', { name: /See it as a picture/ })).not.toBeInTheDocument();
});

const of = (id: number, source: string, key: string, first_ts = '2026-12-21T08:00:00Z') => ({ ...series(id, source, 'salinity', 'salt', NOW), key, first_ts });
const notes = async (items: object[], attribution: object[] = []) => {
  const api = place(items) as Record<string, { body: object }>;
  api['GET /api/v1/entities/5'] = { body: { ...api['GET /api/v1/entities/5']!.body, attribution } };
  stubApi(api);
  const page = await renderApp('/entities/5');
  await screen.findByRole('heading', { name: 'Salinity' });
  const said = screen.queryAllByRole('note').map((n) => n.textContent);
  page.unmount();
  return said;
};

test('a place says what one has to know of its sources, each once', async () => {
  // two series of one source: one note, without a name
  expect(await notes([of(1, 'port_koper', 'port_koper:noise_1:noise'), of(2, 'port_koper', 'port_koper:noise_2:noise')])).toEqual([expect.stringMatching(/^The port's own raw values/)]);
  // beside another source it says whose values it is about
  const credit = { source: 'maribor_air', title: 'Air', attribution: 'City of Maribor' };
  expect(await notes([of(1, 'maribor_air', 'maribor_air:A:o3'), of(2, 'arso_live', 'arso_live:a:o3')], [credit])).toEqual([expect.stringMatching(/^City of Maribor: Informative values/)]);
  expect(await notes([of(1, 'arso_live', 'arso_live:a:o3')])).toEqual([]);
  // what is wrong with two series of Tezno stands beside what holds for the source
  const tezno = ['o3', 'air_temp_c', 'pm10', 'no2', 'nox'].map((v, i) => of(i + 1, 'maribor_air', `maribor_air:TEZNO:${v}`));
  expect(await notes(tezno)).toEqual([/^Informative values/, /^The temperature at Tezno is too high/, /^Dust \(PM10\) at Tezno/, /^Nitrogen dioxide and nitrogen oxides at Tezno/].map((x) => expect.stringMatching(x)));
});

test('a note about old values stands at a place only where some series has them', async () => {
  expect(await notes([of(1, 'eea_aq', 'a', '2010-01-01T00:00:00Z')])).toEqual([]);
  expect(await notes([of(1, 'eea_aq', 'a', '2010-01-01T00:00:00Z'), of(2, 'eea_aq', 'b', '2001-01-01T00:00:00Z')])).toEqual([expect.stringMatching(/2001 to 2004/)]);
});

test('the page of a camera counter says once what it cannot see in the dark', async () => {
  const dark = [expect.stringContaining('does not mean an empty road')];
  const quarter = of(1, 'published', 'published:telraam_nova_gorica:1:car');
  expect(await notes([quarter])).toEqual(dark);
  expect(await notes([quarter, of(2, 'nova_gorica_traffic', 'nova_gorica_traffic:1:car')])).toEqual(dark);
});

test('a series that has ended says to when it has data, and a licence nobody stated is said in words', async () => {
  const ended = { ...series(3, 'published', 'salinity', 'salt', '2026-04-01T08:15:00Z'), latest: null };
  const api = place([ended]) as Record<string, { body: object }>;
  const credit = { source: 'x', title: 'Counters', licence: 'None stated: the README says "Open data"', licence_url: 'https://example.org/l' };
  api['GET /api/v1/entities/5'] = { body: { ...api['GET /api/v1/entities/5']!.body, attribution: [credit] } };
  stubApi(api);
  await renderApp('/entities/5');
  expect(await screen.findByText('data to 1 Apr 2026, 10:15')).toBeInTheDocument();
  expect(screen.getAllByRole('link', { name: 'no licence stated' })[0]).toHaveAttribute('href', 'https://example.org/l');
});

test('a place with more series than are given says so', async () => {
  const many = (n: number) => place(Array.from({ length: n }, (_, i) => series(100 + i, 'eurostat', 'salinity', `v${i}`, NOW)));
  stubApi(many(500));
  const { unmount } = await renderApp('/entities/5');
  expect(await screen.findByText(/These are the first 500 series/)).toBeInTheDocument();
  unmount();
  stubApi(many(499));
  await renderApp('/entities/5');
  await screen.findByRole('heading', { name: 'Salinity' });
  expect(screen.queryByText(/These are the first/)).not.toBeInTheDocument();
});

const whole = { series_id: 77, key: 'ec:si:public_power:solar', source: 'energy_charts', quantity: 'electric_generation', name: 'Generation: solar', unit: 'MW' };
const plant = (kind: string, items: object[], me: object) => {
  const api = place(items) as Record<string, { body: object }>;
  api['GET /api/v1/entities/5'] = { body: { ...api['GET /api/v1/entities/5']!.body, name: 'Bate 1', type: 'small_power_plant', plant_kind: kind, power_mw: 0.015 } };
  return { ...api, 'GET /api/v1/auth/me': { body: me }, 'GET /api/v1/series': { body: { items: [{ ...whole, series_id: 78, key: `${whole.key}_x` }, whole], next: null, attribution: [] } } };
};
const NONE = /We have no measurements of the production/;
const UNSEEN = /Among the data you may see there are no measurements/;

test('a plant without production says so, and leads to that of its kind in the country', async () => {
  stubApi(plant('solar', [], person('admin', { sees_everything: true })));
  await renderApp('/entities/5');
  expect(await screen.findByText(NONE)).toBeInTheDocument();
  expect(await screen.findByRole('link', { name: 'Solar production in all Slovenia' })).toHaveAttribute('href', '/series/77');
  expect(screen.getByText('Installed power')).toBeInTheDocument();
  expect(screen.queryByText(/No series you may see/)).not.toBeInTheDocument();
});

test('who does not see everything reads the same at every plant, with the flow of the river or without', async () => {
  stubApi(plant('hydro', [series(1, 'plants_live', 'discharge', 'River flow at HE Fala', NOW)], ANONYMOUS));
  await renderApp('/entities/5');
  expect(await screen.findByText(UNSEEN)).toBeInTheDocument();
  expect(screen.queryByText(NONE)).not.toBeInTheDocument();
  expect(screen.getByRole('heading', { name: 'River flow at the plant' })).toBeInTheDocument();
});

test('a plant whose production is shown has no such line', async () => {
  stubApi(plant('thermal', [series(1, 'entsoe', 'electric_generation', 'Generation, TE Šoštanj 5', NOW)], person('analyst')));
  await renderApp('/entities/5');
  expect(await screen.findByRole('button', { name: 'Chart' })).toBeInTheDocument();
  expect(screen.queryByText(UNSEEN)).not.toBeInTheDocument();
});
