// The page of the measuring places, and the maps opened on the municipality, with an API that answers from a table.
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { person, renderApp, stubApi } from '../../test/app';

vi.mock('../../components/map/Leaflet', async (actual) => ({
  ...(await actual<typeof import('../../components/map/Leaflet')>()),
  LeafletMap: ({ label, focus, dots }: { label: string; focus?: { name: string }; dots?: { id: number; tip: string[] }[] }) => (
    <div role="region" aria-label={label} data-focus={focus?.name}>
      {dots?.map((d) => <i key={d.id}>{d.tip.join(' | ')}</i>)}
    </div>
  ),
}));

const square = (x: number) => ({ type: 'Polygon', coordinates: [[[x, 46], [x + 0.2, 46], [x + 0.2, 46.2], [x, 46.2], [x, 46]]] });
const NOW = new Date().toISOString();
const BEFORE = new Date(Date.now() - 30 * 3600_000).toISOString();
const series = (series_id: number, quantity_name: string, state: string, more: object = {}) => ({
  series_id, source: 'example', quantity: null, quantity_name, variable: null, name: null, unit: 'Cel', state, reason: null, last_ts: NOW, last_value: 1.5,
  flag: null, interval_s: 600, late_after_s: 3000, silent_after_s: 23400, silent_since: null, share_30d: 0.978, alerts: [], ...more,
}); // prettier-ignore
const station = (entity_id: number, name: string, state: string, list: object[], more: object = {}) => ({
  entity_id, name, type: 'monitoring_station', kind: null, lon: 14.1, lat: 46.1, municipality_id: 1, state, last_ts: NOW, silent_since: null,
  sources: [{ name: 'example', title: 'Example feed', publisher: 'Example owner', restricted: false }], series: list, ...more,
}); // prettier-ignore
const alert = { alert_id: 1, rule: 'stale', title: 'No values', level: 'warning', opened_at: BEFORE };
const STATIONS = [
  station(5, 'Mill', 'works', [series(50, 'Air temperature', 'works')]),
  station(6, 'Bridge', 'partly', [series(60, 'Water level', 'works'), series(61, 'Humidity', 'silent', { last_ts: BEFORE, silent_since: BEFORE })]),
  station(7, 'School', 'silent', [series(70, 'PM10', 'silent', { alerts: [alert] })], { silent_since: BEFORE, last_ts: BEFORE }),
];
const answer = (stations: { state: string }[], alerts_shown = true) => {
  const n = (state: string) => stations.filter((s) => s.state === state).length;
  return {
    at: NOW, area: 'own', alerts_shown, attribution: [], stations,
    totals: { stations: stations.length, works: n('works'), partly: n('partly'), late: n('late'), silent: n('silent'), off: n('off') },
  }; // prettier-ignore
};
const empty = { items: [], next: null, attribution: [] };
const TABLE = {
  'GET /api/v1/auth/me': { body: person('viewer', { orgs: [{ slug: 'example', title: 'Example' }] }) },
  'GET /api/v1/news': { body: { unread: 0, items: [] } },
  'GET /api/v1/alerts': { body: empty },
  'GET /api/v1/quantities': { body: { items: [] } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [{ entity_id: 2, name: 'Next', geometry: square(14.2) }], rivers: [], bands: [] } },
  'GET /api/v1/org/example': {
    body: {
      slug: 'example', title: 'Example', municipality: { entity_id: 1, name: 'Example' }, neighbours: [{ entity_id: 2, name: 'Next', border: square(14.2) }], bbox: [14, 46, 14.2, 46.2],
      bbox_around: [14, 46, 14.4, 46.2], border: square(14), dashboards: [], modules: ['sensors', 'map', 'objects'], emblem: null,
    }, // prettier-ignore
  },
  'GET /api/v1/org/example/sensors': { body: answer(STATIONS) },
};

test('what needs a look comes first, with what is missing, since when and whose it is', async () => {
  stubApi(TABLE);
  await renderApp('/org/example/sensors');
  expect(await screen.findByText('2 of 3 measuring places need a look.')).toBeVisible();
  const list = screen.getByRole('region', { name: 'Measuring places' });
  expect(within(list).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual(['School', 'Bridge', 'Mill']);
  expect(within(list).getByText(/Silent since .*30 hours/)).toBeVisible();
  expect(within(list).getByText('1 of 2 measurements does not come: Humidity')).toBeVisible();
  expect(within(list).getByText(/^No values, since/)).toBeVisible();
  expect(within(list).getAllByText(/Example owner/)).toHaveLength(3);
  expect(within(list).queryByText('97 %')).toBeNull();
  await userEvent.click(within(list).getByText('2 measurements'));
  expect((await within(list).findAllByText('97 %')).length).toBeGreaterThan(0); // never rounded up to more than came
});

test('a state chosen above leaves only its places', async () => {
  stubApi(TABLE);
  await renderApp('/org/example/sensors');
  await userEvent.click(await screen.findByRole('button', { name: /Works in part/ }));
  expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual(['Bridge']);
  await userEvent.click(screen.getByRole('button', { name: /Works in part/ }));
  expect(screen.getAllByRole('heading', { level: 3 })).toHaveLength(3);
});

test('of many places those are found that are looked for, by name, by what they measure and by kind', async () => {
  const many = Array.from({ length: 14 }, (_, i) => station(100 + i, `Stand ${i}`, 'works', [series(200 + i, 'Free bicycles', 'works', { quantity: 'bikes_available' })], { type: 'bike_station' }));
  stubApi({ ...TABLE, 'GET /api/v1/org/example/sensors': { body: answer([...STATIONS, ...many]) } });
  await renderApp('/org/example/sensors');
  const names = () => screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
  const search = await screen.findByRole('searchbox', { name: 'Search by name or measurement' });
  await userEvent.type(search, 'brid');
  expect(names()).toEqual(['Bridge']);
  await userEvent.clear(search);
  await userEvent.type(search, 'pm10');
  expect(names()).toEqual(['School']);
  await userEvent.clear(search);
  await userEvent.selectOptions(screen.getByRole('combobox', { name: 'What it measures' }), 'bikes');
  expect(names()).toHaveLength(14);
  expect(screen.getByRole('button', { name: /0 ?Silent/ })).toBeDisabled();
});

test('a gauge is found by its stream, and on the map one from files says its value and its date', async () => {
  const many = Array.from({ length: 12 }, (_, i) => station(100 + i, `Stand ${i}`, 'works', [series(200 + i, 'Free bicycles', 'works')]));
  const gauge = station(8, 'Upper weir', 'off', [series(80, 'Water level', 'off', { reason: 'archive', live: false })], { river: 'Čista' });
  stubApi({ ...TABLE, 'GET /api/v1/org/example/sensors': { body: answer([...many, gauge]) } });
  await renderApp('/org/example/sensors');
  await userEvent.type(await screen.findByRole('searchbox', { name: 'Search by name or measurement' }), 'cista');
  expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual(['Upper weir']);
  expect(within(screen.getByRole('region', { name: 'Measuring places' })).getByRole('img', { name: 'Not expected' })).toBeVisible();
  expect(screen.getByRole('region', { name: 'Map of the measuring places' })).toHaveTextContent(/^Upper weir \| Water level 1\.5 °C \| .*20\d\d.*, from a file, not live$/);
});

test('the map of the places has a gauge from files with its value and its date, and not among those that send now', async () => {
  const gauge = station(8, 'Upper weir', 'off', [series(80, 'Water level', 'off', { reason: 'archive', live: false })]);
  const site = (entity_id: number, name: string) => ({ entity_id, name, type: 'monitoring_station', lon: 14.1, lat: 46.1, n_series: 1, last_ts: NOW, groups: [{ kind: 'measured', source: 'example', n: 1 }] });
  stubApi({
    ...TABLE,
    'GET /api/v1/org/example/sensors': { body: answer([STATIONS[0]!, gauge]) },
    'GET /api/v1/map/sites': { body: { sites: [site(5, 'Mill'), site(8, 'Upper weir')], unplaced: [] } },
    'GET /api/v1/sources': { body: { items: [], next: null } },
    'GET /api/v1/events/types': { body: { items: [] } },
  });
  await renderApp('/org/example/map');
  const map = await screen.findByRole('region', { name: 'Map: Example' });
  await waitFor(() => expect(map).toHaveTextContent(/Upper weir \| Water level 1\.5 °C \| .*20\d\d.*, from a file, not live/));
  expect(map).toHaveTextContent('Mill | 1 series');
  await userEvent.click(screen.getByRole('checkbox', { name: 'Live only (1)' }));
  expect(map).not.toHaveTextContent('Upper weir');
});

test('who may not see the alerts sees the states; no places and all well are said in words', async () => {
  stubApi({ ...TABLE, 'GET /api/v1/org/example/sensors': { body: answer(STATIONS, false) } });
  const first = await renderApp('/org/example/sensors');
  expect(await screen.findByRole('heading', { level: 3, name: 'School' })).toBeVisible();
  expect(screen.queryByText('Open alerts on the data')).toBeNull();
  first.unmount();
  stubApi({ ...TABLE, 'GET /api/v1/org/example/sensors': { body: answer([]) } });
  const second = await renderApp('/org/example/sensors');
  expect(await screen.findByText('There is no measuring place here that you may see.')).toBeVisible();
  second.unmount();
  stubApi({ ...TABLE, 'GET /api/v1/org/example/sensors': { body: answer([STATIONS[0]!]) } });
  await renderApp('/org/example/sensors');
  expect(await screen.findByText('The one measuring place works.')).toBeVisible();
});

test('the map of objects opens on the municipality, with its own numbers and without the water supply', async () => {
  localStorage.clear();
  const type = (code: string, name: string, n: number) => ({ code, name, geom_kind: 'point', critical: true, n, n_placed: n, sources: [] });
  const types = [type('fire_station', 'Fire station', 12), type('reservoir', 'Reservoir', 77)];
  const answers = {
    ...TABLE,
    'GET /api/v1/entities/types': { body: { items: types, networks: [], attribution: [] } },
    'GET /api/v1/sources': { body: { items: [] } },
  };
  const calls = stubApi(answers);
  const seen = await renderApp('/org/example/objects');
  expect(await screen.findByRole('checkbox', { name: /Fire station/ })).toBeChecked();
  expect(screen.getByText('12 objects on the map')).toBeVisible();
  const asked = calls.map((c) => new URL(c.url)).find((u) => u.pathname === '/api/v1/entities/types')!;
  expect(asked.searchParams.getAll('municipality')).toEqual(['1']);
  expect(screen.queryByText('Reservoir')).toBeNull();
  expect(screen.getByRole('region', { name: 'Map of objects: Example' })).toHaveAttribute('data-focus', 'Example');
  expect(localStorage.getItem('soca-objects-on')).toBeNull(); // the map of the country keeps its own choice
  seen.unmount();
  stubApi({ ...answers, 'GET /api/v1/auth/me': { body: person('admin') } });
  await renderApp('/org/example/objects');
  expect(await screen.findByText('Reservoir')).toBeVisible();
});
