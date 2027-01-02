import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { ahead, placed } from './components/SeriesChart';
import { after } from './components/status/SmallCurve';
import en from './i18n/locales/en.json';
import sl from './i18n/locales/sl.json';
import { ANONYMOUS, person, renderApp, stubApi } from './test/app';

vi.mock('./components/TimeChart', () => ({
  default: (props: { label: string; ts: string[]; value: (number | null)[]; unit: string; lines?: { value: number; label: string }[]; forecast?: { ts: string[]; value: (number | null)[] } }) => (
    <div data-testid="chart" data-drawn={JSON.stringify([props.unit, props.value, props.lines, props.forecast?.value])}>{`${props.label} ${props.ts.length}${props.forecast ? `, forecast ${props.forecast.ts.length}` : ''}`}</div>
  ),
}));

// Leaflet draws nothing in a page without layout: the test sees the dots it would draw instead
vi.mock('./components/map/Leaflet', async (actual) => ({
  ...(await actual<typeof import('./components/map/Leaflet')>()),
  LeafletMap: (props: { dots: { id: number; tip: string[] }[] }) => (
    <ul data-testid="dots">
      {props.dots.map((d) => (
        <li key={d.id}>{d.tip[0]}</li>
      ))}
    </ul>
  ),
}));

const CREDIT = { source: 'arso_hydro', title: 'ARSO rivers', attribution: 'Vir: ARSO', licence: 'CC BY 4.0', licence_url: 'https://example.org/cc' };
const SERIES = {
  place: 'Bača pri Modreju',
  series_id: 2, key: 'arso:hydro:surface:8500:discharge_m3s:daily', source: 'arso_hydro', entity_id: 1049,
  quantity: 'discharge', variable: 'discharge_m3s', unit: 'm3/s', statistic: 'mean', period_s: 86400,
  time_label: 'local_day', time_source: 'feed', kind: 'measured', official: true, access_class: 'public',
  first_ts: '1940-01-01T00:00:00Z', last_ts: '2024-12-31T00:00:00Z', n_obs: 29184,
};
const LATEST = { ts: '2024-12-31T00:00:00Z', value: 3.25, prev_ts: '2024-12-30T00:00:00Z', prev_value: 3.3 };
const DATA = {
  series_id: 2, unit: 'm3/s', start: '2024-01-01T00:00:00Z', end: '2024-12-31T00:00:01Z', resolution: 'raw',
  ts: ['2024-12-29T00:00:00Z', '2024-12-30T00:00:00Z', '2024-12-31T00:00:00Z'], value: [4.5, null, 3.25], attribution: [CREDIT],
};
const SOURCE = {
  name: 'arso_hydro', title: 'ARSO rivers', domain: 'hydro', publisher: 'ARSO', access_class: 'public', n_series: 3250, n_obs: 5000000,
  licence: 'CC BY 4.0', licence_url: 'https://example.org/cc', attribution: 'Vir: ARSO', landing_url: 'javascript:alert(1)',
  first_ts: '1940-01-01T00:00:00Z', last_ts: '2024-12-31T00:00:00Z',
};
const BASE = {
  'GET /api/v1/events': { body: { items: [], next: null, attribution: [] } },
  'GET /api/v1/forecasts/warnings': { body: { items: [], next: null, attribution: [] } },
  'GET /api/v1/auth/me': { body: ANONYMOUS },
  'GET /api/v1/quantities': { body: { items: [{ code: 'discharge', name: 'Discharge', unit: 'm3/s' }] } },
};

/** The catalogue is for those who are logged in. */
const READER = { ...BASE, 'GET /api/v1/auth/me': { body: person('viewer') } };

const GROUPS = [
  { domain: 'hydro', quantity: 'discharge', source: 'arso_hydro', n_series: 300, n_obs: 4_000_000 },
  { domain: 'hydro', quantity: 'water_level', source: 'arso_hydro', n_series: 200, n_obs: 1_000_000 },
  { domain: 'meteo', quantity: 'air_temperature', source: 'arso_live', n_series: 40, n_obs: 90_000 },
];

const CATALOGUE = {
  ...READER,
  'GET /api/v1/sources': { body: { items: [SOURCE] } },
  'GET /api/v1/catalogue': { body: { groups: GROUPS } },
  'GET /api/v1/entities': { body: { items: [{ entity_id: 1049, type: 'monitoring_station', name: 'Bača pri Modreju', geom_quality: 'exact' }], attribution: [] } },
  'GET /api/v1/series': { body: { items: [SERIES], next: null, attribution: [CREDIT] } },
  'GET /api/v1/series/2': { body: { ...SERIES, latest: LATEST, attribution: [CREDIT], meta: {} } },
  'GET /api/v1/series/2/data': { body: DATA },
  'GET /api/v1/series/2/rules': { body: { series_id: 2, items: [] } },
};

test('the catalogue goes from a field to a source', async () => {
  const calls = stubApi(CATALOGUE);
  const { router } = await renderApp('/catalogue');
  // all sources, with licence and coverage, while nothing is chosen
  expect(await screen.findByRole('link', { name: 'ARSO rivers' })).toHaveAttribute('href', '/catalogue/sources/arso_hydro');
  expect(screen.getByText('1 Jan 1940 – 31 Dec 2024')).toBeInTheDocument();
  // the graph: a field leads on to its quantities and sources, counted
  const fields = within(await screen.findByRole('group', { name: 'Field' }));
  const water = fields.getByRole('button', { name: /Water/ });
  expect(water).toHaveTextContent('500');
  await userEvent.click(water);
  expect(router.state.location.search).toBe('?domain=hydro');
  expect(water).toHaveAttribute('aria-pressed', 'true');
  expect(screen.getByRole('button', { name: /Field Water/ })).toBeInTheDocument(); // the choice as a chip
  // a series is described by its place and statistic, with a way to its place on the map
  await screen.findByRole('button', { name: 'Discharge' });
  expect(screen.getByRole('link', { name: 'Bača pri Modreju' })).toHaveAttribute('href', '/entities/1049');
  expect(screen.getByRole('link', { name: 'Show Bača pri Modreju on the map' })).toHaveAttribute('href', '/map?place=1049');
  expect(screen.getByText('mean, 1 d; official')).toBeInTheDocument();
  expect(calls.some((c) => c.url.includes('/api/v1/series?') && c.url.includes('domain=hydro'))).toBe(true);
  expect(screen.queryByRole('link', { name: /Download Parquet/ })).not.toBeInTheDocument(); // nobody may not

});

test('a series chosen in the catalogue shows a first look; a search finds places and series', async () => {
  stubApi(CATALOGUE);
  const { router } = await renderApp('/catalogue?domain=hydro');
  // choosing it shows a first look at it below the list, and the choice is in the address
  await userEvent.click(await screen.findByRole('button', { name: 'Discharge' }));
  expect(router.state.location.search).toBe('?domain=hydro&series=2');
  const panel = within(await screen.findByRole('region', { name: 'Discharge at Bača pri Modreju' }));
  expect(await panel.findByTestId('chart')).toBeInTheDocument();
  expect(await panel.findByText('The last year in numbers')).toBeInTheDocument();
  expect(await panel.findByText('Values')).toBeInTheDocument();
  expect(panel.getByRole('link', { name: 'Show on the map' })).toHaveAttribute('href', '/map?place=1049');
  await userEvent.click(panel.getByRole('button', { name: 'Close' }));
  expect(router.state.location.search).toBe('?domain=hydro');

  await userEvent.type(screen.getByRole('searchbox'), 'bača');
  await waitFor(() => expect(router.state.location.search).toBe('?domain=hydro&q=ba%C4%8Da'));
  // the place is found too, listed below the series (whose description names it as well)
  await waitFor(() => expect(screen.getAllByRole('link', { name: 'Bača pri Modreju' })).toHaveLength(2));
  for (const link of screen.getAllByRole('link', { name: 'Bača pri Modreju' })) expect(link).toHaveAttribute('href', '/entities/1049');
  expect(screen.getByText('monitoring station')).toBeInTheDocument();
  expect(screen.getByText('m³/s')).toBeInTheDocument();
  expect(document.querySelector('[data-credits]')).toHaveTextContent(/: ARSO/);
});

test('a person of an institution that may download is offered Parquet of the choice', async () => {
  stubApi({
    ...READER,
    'GET /api/v1/auth/me': { body: { ...person('viewer'), may_download: true } },
    'GET /api/v1/sources': { body: { items: [SOURCE] } },
    'GET /api/v1/catalogue': { body: { groups: GROUPS } },
    'GET /api/v1/series': { body: { items: [SERIES], next: null, attribution: [CREDIT] } },
  });
  await renderApp('/catalogue?quantity=discharge');
  const link = await screen.findByRole('link', { name: /Download Parquet/ });
  expect(link).toHaveTextContent(/300 series, 4\.00M values/); // compact numbers differ a little between ICU versions
  // the file comes only after the licences of its sources are agreed to
  await userEvent.click(link);
  const dialog = within(await screen.findByRole('dialog', { name: 'Licence of the data' }));
  expect(dialog.getByText('ARSO rivers')).toBeInTheDocument();
  expect(dialog.getByRole('link', { name: 'CC BY 4.0' })).toHaveAttribute('href', 'https://example.org/cc');
  expect(dialog.getByText('Cite as: Vir: ARSO')).toBeInTheDocument();
  expect(dialog.getByRole('button', { name: 'Download' })).toBeDisabled();
  await userEvent.click(dialog.getByRole('checkbox'));
  expect(dialog.getByRole('link', { name: 'Download' })).toHaveAttribute('href', '/api/v1/download?quantity=discharge');
  await userEvent.keyboard('{Escape}');
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});

test('a visitor sees Slovenia now and the map, not the overview or the catalogue', async () => {
  stubApi({ ...BASE, 'GET /api/v1/auth/providers': { body: { providers: [] } } });
  const { router } = await renderApp('/catalogue');
  await waitFor(() => expect(router.state.location.pathname).toBe('/login'));
  const menu = within(screen.getByRole('navigation'));
  expect(menu.getByRole('link', { name: 'Slovenia now' })).toBeInTheDocument();
  expect(menu.getByRole('link', { name: 'Map' })).toBeInTheDocument();
  expect(menu.queryByRole('link', { name: 'Overview' })).not.toBeInTheDocument();
  expect(menu.queryByRole('link', { name: 'Catalogue' })).not.toBeInTheDocument();
});

test('a source without a stated licence says so in words, with what our record says beyond that', async () => {
  const page = async (licence: string) => {
    stubApi({ ...READER, 'GET /api/v1/sources/arso_hydro': { body: { ...SOURCE, licence } }, 'GET /api/v1/series': { body: { items: [SERIES], next: null, attribution: [] } } });
    const { unmount } = await renderApp('/catalogue/sources/arso_hydro');
    const said = (await screen.findByText('None stated')).textContent;
    unmount();
    return said;
  };
  expect(await page('not stated by the publisher')).not.toMatch(/publisher/);
  expect(await page('None found on the site (read on 23 Dec 2026)')).toMatch(/read on 23 Dec 2026/);
});

test('a source shows its licence and its series, a page at a time', async () => {
  const calls = stubApi({
    ...READER,
    'GET /api/v1/sources/arso_hydro': { body: SOURCE },
    'GET /api/v1/series': { body: { items: [SERIES], next: 'Mg', attribution: [CREDIT] } },
  });
  await renderApp('/catalogue/sources/arso_hydro');
  expect(await screen.findByRole('heading', { level: 1, name: 'ARSO rivers' })).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Text of the licence' })).toHaveAttribute('href', 'https://example.org/cc');
  expect(screen.queryByText('javascript:alert(1)')).not.toBeInTheDocument(); // an address that is not of the web is not shown as one
  await userEvent.click(await screen.findByRole('button', { name: 'Show more' }));
  const asked = calls.filter((c) => new URL(c.url).pathname.endsWith('/series')).map((c) => new URL(c.url).searchParams);
  expect(asked[0]!.get('source')).toBe('arso_hydro');
  expect(asked.at(-1)!.get('cursor')).toBe('Mg');
});

test('a source links to the files we got from the publisher, and to nothing before there are any', async () => {
  const originals = [
    { name: '2023', url: 'https://example.org/reke%202023.xlsx', fetched: '2026-12-24' },
    { name: '2024', url: 'javascript:alert(1)', fetched: '2026-12-25' },
  ];
  stubApi({ ...READER, 'GET /api/v1/sources/arso_hydro': { body: { ...SOURCE, originals } } });
  const { unmount } = await renderApp('/catalogue/sources/arso_hydro');
  expect(await screen.findByRole('link', { name: '2023' })).toHaveAttribute('href', originals[0]!.url);
  expect(screen.queryByRole('link', { name: '2024' })).not.toBeInTheDocument();
  expect(screen.getByText(/We got them by .*25/)).toBeInTheDocument();
  unmount();
  stubApi({ ...READER, 'GET /api/v1/sources/arso_hydro': { body: SOURCE } });
  await renderApp('/catalogue/sources/arso_hydro');
  await screen.findByRole('heading', { level: 1, name: 'ARSO rivers' });
  expect(screen.queryByText('Original files')).not.toBeInTheDocument();
});

test('on the Slovenian page of a source quantities have Slovenian names, with the name of the registry below', async () => {
  const variable = { quantity: 'discharge', first_ts: '1940-01-01T00:00:00Z', last_ts: '2024-12-31T00:00:00Z', n_series: 1, n_obs: 9 };
  const calls = stubApi({
    ...READER,
    'GET /api/v1/sources/arso_hydro': { body: SOURCE },
    'GET /api/v1/quantities': { body: { items: [{ code: 'discharge', name: 'Pretok', unit: 'm3/s' }] } },
    'GET /api/v1/catalogue': { body: { groups: [], n_variables: 1, variables: [{ ...variable, variable: 'discharge_m3s' }] } },
    'GET /api/v1/series': { body: { items: [{ ...SERIES, name: 'Mean daily discharge' }], next: null, attribution: [CREDIT] } },
  });
  await renderApp('/catalogue/sources/arso_hydro');
  // in English the name of the registry leads, and nothing is said twice
  expect(await screen.findByRole('link', { name: 'Mean daily discharge' })).toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', { name: /^Menu of/ }));
  await userEvent.click(screen.getByRole('button', { name: 'Slovensko' }));
  expect(await screen.findByRole('link', { name: 'Pretok' })).toBeInTheDocument();
  expect(screen.getByText('Mean daily discharge')).toHaveAttribute('lang', 'en');
  const strips = screen.getByRole('img', { name: /1/ });
  expect(within(strips).getByText('Pretok')).toBeInTheDocument();
  expect(strips.querySelector('title')).toHaveTextContent('Pretok (discharge_m3s)');
  expect(calls.some((c) => c.url.includes('/sources/arso_hydro?lang=sl'))).toBe(true);
});

test('two variables of one quantity are told apart by their names, by the code only where the names do not do it', async () => {
  const one = { quantity: 'discharge', first_ts: '1940-01-01T00:00:00Z', last_ts: '2024-12-31T00:00:00Z', n_series: 1, n_obs: 9 };
  const variables = [
    { ...one, variable: 'q_mean', name: 'Mean daily discharge', name_sl: 'Srednji dnevni pretok' },
    { ...one, variable: 'q_high', name: 'Highest discharge', name_sl: null },
    { ...one, variable: 'q_a', name: 'River discharge', name_sl: 'Pretok reke' },
    { ...one, variable: 'q_b', name: 'River discharge', name_sl: 'Pretok reke' },
  ];
  stubApi({
    ...READER,
    'GET /api/v1/sources/arso_hydro': { body: SOURCE },
    'GET /api/v1/quantities': { body: { items: [{ code: 'discharge', name: 'Discharge', unit: 'm3/s' }] } },
    'GET /api/v1/catalogue': { body: { groups: [], n_variables: 4, variables } },
    'GET /api/v1/series': { body: { items: [SERIES], next: null, attribution: [CREDIT] } },
  });
  await renderApp('/catalogue/sources/arso_hydro');
  const strips = await screen.findByRole('img', { name: /4/ });
  const said = () => [...strips.querySelectorAll('g > text:first-of-type')].map((x) => x.textContent);
  expect(said()).toEqual(expect.arrayContaining(['Mean daily discharge', 'Highest discharge', 'q_a', 'q_b']));
  await userEvent.click(screen.getByRole('button', { name: /^Menu of/ }));
  await userEvent.click(screen.getByRole('button', { name: 'Slovensko' }));
  expect(await screen.findByText('Srednji dnevni pretok')).toBeInTheDocument();
  expect(screen.getByText('q_high')).toBeInTheDocument();
});

test('on Slovenian pages a series has a Slovenian name; an English one stands beside it only where there is no other', async () => {
  const one = { ...SERIES, name: 'Mean daily discharge', latest: LATEST };
  const two = { ...one, series_id: 3, key: 'k3', name: 'River discharge', name_sl: 'Pretok reke' };
  stubApi({
    ...BASE,
    'GET /api/v1/quantities': { body: { items: [{ code: 'discharge', name: 'Pretok', unit: 'm3/s' }] } },
    'GET /api/v1/entities/1049': {
      body: { entity_id: 1049, type: 'monitoring_station', name: 'Modrej', access_class: 'public', attrs: {}, xrefs: [], relations: [], series: [one, two], attribution: [CREDIT] },
    },
    'GET /api/v1/series/2': { body: { ...one, attribution: [CREDIT], meta: {} } },
    'GET /api/v1/series/2/data': { body: DATA },
  });
  const { unmount } = await renderApp('/entities/1049');
  expect(await screen.findByRole('link', { name: 'Mean daily discharge' })).toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', { name: 'Language and theme' }));
  await userEvent.click(screen.getByRole('button', { name: 'Slovensko' }));
  expect(await screen.findByRole('link', { name: 'Pretok' })).toHaveAttribute('href', '/series/2');
  expect(screen.getByText(/Mean daily discharge/)).toHaveAttribute('lang', 'en');
  expect(screen.getByRole('link', { name: 'Pretok reke' })).toHaveAttribute('href', '/series/3');
  expect(screen.queryByText(/River discharge/)).not.toBeInTheDocument();
  unmount();
});

test('a series page says what the curve says, and offers the same values as a file', async () => {
  const calls = stubApi({
    ...BASE,
    'GET /api/v1/series/2': { body: { ...SERIES, latest: LATEST, attribution: [CREDIT], meta: {} } },
    'GET /api/v1/series/2/data': { body: DATA },
  });
  await renderApp('/series/2');
  expect(await screen.findByRole('heading', { level: 1, name: 'Discharge' })).toBeInTheDocument();
  expect(await screen.findByTestId('chart')).toHaveTextContent('Discharge 3');
  // a daily value is shown with its day, not with an hour
  expect(screen.getByText('From 29 Dec 2024 to 31 Dec 2024: lowest 3.25 m³/s, highest 4.5 m³/s, last 3.25 m³/s.')).toBeInTheDocument();
  const asked = new URL(calls.find((c) => c.url.includes('/data'))!.url).searchParams;
  expect(asked.get('end')).toBe('2024-12-31T00:00:01.000Z'); // the range ends at the series' last value, not today
  expect(asked.get('start')).toBe('2024-01-01T00:00:00.000Z');
  const csv = new URL(screen.getByRole('link', { name: /Download these values as CSV \(3 lines\)/ }).getAttribute('href')!, 'http://x');
  expect(csv.pathname).toBe('/api/v1/series/2/data');
  expect(Object.fromEntries(csv.searchParams)).toMatchObject({ format: 'csv', resolution: 'raw', start: asked.get('start'), end: asked.get('end') });
  expect(screen.getByText('the local day; given by the source')).toBeInTheDocument();
  expect(screen.getByText('measured, measured by the responsible authority')).toBeInTheDocument();

  await userEvent.click(screen.getByRole('button', { name: 'All' }));
  await vi.waitFor(() =>
    expect(calls.some((c) => new URL(c.url).searchParams.get('start') === '1940-01-01T00:00:00.000Z')).toBe(true),
  );
});

test('the wind is in km/h in all of a chart: curve, axis, lines, forecast and words; the file says that it has m/s', async () => {
  const wind = { ...SERIES, quantity: 'wind_speed', variable: 'ff_val', unit: 'm/s', period_s: 3600, time_label: 'instant', last_ts: '2024-12-31T00:00:00Z' };
  const rule = { rule: 'x', level: 'warning', label: 'Limit', value: 25, unit: 'm/s', basis: null, basis_url: null, compared: null };
  const run = { issue_time: '2024-12-31T00:20:00Z', version: '1', kind: 'baseline', step: '0 days 01:00:00', values: [{ ts: '2024-12-31T01:00:00Z', p10: 5, p50: 10, p90: 15 }] };
  stubApi({
    ...BASE,
    'GET /api/v1/series/2': { body: { ...wind, latest: { ...LATEST, value: 10 }, attribution: [CREDIT], meta: {} } },
    'GET /api/v1/series/2/data': { body: { ...DATA, unit: 'm/s', value: [20, null, 10] } },
    'GET /api/v1/series/2/rules': { body: { series_id: 2, items: [rule] } },
    'GET /api/v1/series/2/forecast': { body: { series_id: 2, group: 'x', model: 'persistence', models: [], reference: 'persistence', forecast: run, evaluation: [] } },
  });
  await renderApp('/series/2');
  await waitFor(() =>
    expect(JSON.parse(screen.getByTestId('chart').dataset.drawn!)).toEqual(['km/h', [72, null, 36], [{ value: 90, level: 'warning', label: 'Limit 90' }], [36, 36]]),
  );
  expect(screen.getByText(/lowest 36 km\/h, highest 72 km\/h, last 36 km\/h\.$/)).toBeInTheDocument();
  expect(screen.getByText(/Limit, 90 km\/h/)).toBeInTheDocument();
  expect(screen.getByText(/In the file the wind is in m\/s/)).toBeInTheDocument();
});

test('readings that nobody validates are said to be so, on the curve and with what cannot be compared', async () => {
  const credit = { source: 'pc_fvg', title: 'Rivers across the border', attribution: 'Fonte: Protezione Civile', licence: 'CC BY 4.0' };
  stubApi({
    ...BASE,
    'GET /api/v1/series/2': { body: { ...SERIES, source: 'pc_fvg', official: false, latest: LATEST, attribution: [credit], meta: {} } },
    'GET /api/v1/series/2/data': { body: { ...DATA, attribution: [credit] } },
  });
  await renderApp('/series/2');
  expect(await screen.findByText(/automatic readings, not validated/)).toBeInTheDocument();
  expect(screen.getByRole('note')).toHaveTextContent('levels of two gauges cannot be compared');
});

test('a note about old values stands only on a series that has them', async () => {
  const radiation = (id: number, first_ts: string) => ({
    [`GET /api/v1/series/${id}`]: { body: { ...SERIES, source: 'radioaktivnost', first_ts, latest: LATEST, attribution: [CREDIT], meta: {} } },
    [`GET /api/v1/series/${id}/data`]: { body: DATA },
  });
  stubApi({ ...BASE, ...radiation(2, '2006-03-13T00:00:00Z'), ...radiation(3, '2018-09-03T00:00:00Z') });
  const { unmount } = await renderApp('/series/2');
  expect(await screen.findByRole('note')).toHaveTextContent('one hour late');
  unmount();
  await renderApp('/series/3');
  await screen.findByTestId('chart');
  expect(screen.queryByRole('note')).not.toBeInTheDocument();
});

test('camera counters say that they see no kinds in the dark, other sets of their source do not', async () => {
  const of = (id: number, key: string) => ({
    [`GET /api/v1/series/${id}`]: { body: { ...SERIES, key, source: 'published', latest: LATEST, attribution: [CREDIT], meta: {} } },
    [`GET /api/v1/series/${id}/data`]: { body: DATA },
  });
  stubApi({ ...BASE, ...of(2, 'published:telraam_ljubljana:1:car'), ...of(3, 'published:gw_ljubljana:a:b:level'), ...of(4, 'published:telraam_nova_gorica:1:night') });
  const { unmount } = await renderApp('/series/2');
  expect(await screen.findByRole('note')).toHaveTextContent('does not mean an empty road');
  unmount();
  for (const id of [3, 4]) {
    const page = await renderApp(`/series/${id}`);
    await screen.findByTestId('chart');
    expect(screen.queryByRole('note')).not.toBeInTheDocument();
    page.unmount();
  }
});

test('a source without a note shows none', async () => {
  stubApi({
    ...BASE,
    'GET /api/v1/series/2': { body: { ...SERIES, latest: LATEST, attribution: [CREDIT], meta: {} } },
    'GET /api/v1/series/2/data': { body: DATA },
  });
  await renderApp('/series/2');
  await screen.findByTestId('chart');
  expect(screen.queryByRole('note')).not.toBeInTheDocument();
  expect(screen.queryByText(/not validated/)).not.toBeInTheDocument();
});

test('a forecast series shows the newest run of one model and how good the model has been', async () => {
  const lead = (lead_bucket: number, text: string, n: number, mae: number, ref: number, coverage: number) => ({
    lead_bucket, lead: text, n, mae, rmse: 1.5 * mae, mae_reference: ref, skill: 1 - mae / ref, coverage_80: coverage,
  });
  const FORECAST = {
    series_id: 2, group: 'rivers', model: 'persistence', models: ['persistence', 'seasonal_naive'], reference: 'seasonal_naive',
    forecast: {
      issue_time: '2026-12-21T00:20:00Z', version: '1', kind: 'baseline', step: '0 days 01:00:00',
      values: [
        { ts: '2026-12-21T01:00:00Z', p10: 3, p50: 3.2, p90: 3.5 },
        { ts: '2026-12-21T02:00:00Z', p10: 2.9, p50: 3.2, p90: 3.6 },
      ],
    },
    evaluation: [
      { origin: 'backtest', first: '2020-06-25', last: '2020-09-11', days: 66, leads: [lead(1, '1-6 h', 398, 0.2, 0.5, 0.82), lead(7, '7-24 h', 1100, 0.6, 0.5, 0.8)] },
      { origin: 'live', first: '2026-12-21', last: '2026-12-21', days: 1, leads: [lead(1, '1-6 h', 6, 0.1, 0.2, 1)] },
    ],
  };
  stubApi({
    ...BASE,
    'GET /api/v1/series/2': {
      body: { ...SERIES, last_ts: '2026-12-21T00:00:00Z', latest: LATEST, attribution: [CREDIT], meta: {} },
    },
    'GET /api/v1/series/2/data': { body: DATA },
    'GET /api/v1/series/2/rules': { body: { series_id: 2, items: [] } },
    'GET /api/v1/series/2/forecast': { body: FORECAST },
  });
  await renderApp('/series/2');
  const part = within(await screen.findByRole('region', { name: 'Forecast' }));
  // the curve is drawn on in the chart of the data, but not in a year of it, where it would be a speck
  expect(await screen.findByTestId('chart')).toHaveTextContent(/^Discharge 3$/);
  await userEvent.click(screen.getByRole('button', { name: '7 days' }));
  await waitFor(() => expect(screen.getByTestId('chart')).toHaveTextContent('Discharge 3, forecast 2'));
  expect(screen.getByText(/^Forecast issued 21 Dec 2026/)).toBeInTheDocument();
  expect(part.getByText(/last value carried forward, issued 21 Dec 2026/)).toBeInTheDocument();
  // history and the issued forecasts are two lines, never added together
  const plot = part.getByRole('img', { name: /^RMSE by prediction horizon/ });
  expect(plot).toHaveAccessibleName(/tried on history: 1–6 h 0\.3, 7–24 h 0\.9; forecasts issued: 1–6 h 0\.15$/);
  expect(part.getByText(/^Tried on history: forecasts for 25 Jun 2020 to 11 Sept 2020/)).toBeInTheDocument();
  expect(part.queryByRole('table')).toBeNull();
});

test('the live feed of a well leads to the readings of the well that are forecast', async () => {
  stubApi({
    ...BASE,
    'GET /api/v1/series/2': { body: { ...SERIES, latest: LATEST, attribution: [CREDIT], meta: {} } },
    'GET /api/v1/series/2/data': { body: DATA },
    'GET /api/v1/series/2/rules': { body: { series_id: 2, items: [] } },
    'GET /api/v1/series/2/forecast': {
      body: { series_id: 2, group: null, model: null, models: [], reference: 'seasonal_naive', beside: 7, forecast: null, evaluation: [] },
    },
  });
  await renderApp('/series/2');
  const part = within(await screen.findByRole('region', { name: 'Forecast' }));
  expect(part.getByRole('link', { name: 'See the forecast' })).toHaveAttribute('href', '/series/7');
});

test('the mean of a day lies in the middle of the day over hourly readings', () => {
  expect(placed('2026-12-23T00:00:00Z', '1 days 00:00:00', 3600)).toBe('2026-12-22T12:00:00.000Z');
  expect(placed('2026-12-23T00:00:00Z', '1 days 00:00:00', 86400)).toBe('2026-12-23T00:00:00Z');
  expect(placed('2026-12-23T01:00:00Z', '0 days 01:00:00', 3600)).toBe('2026-12-23T01:00:00Z');
});

test('a forecast is drawn only after the last measured value, and goes on from it', () => {
  const run = {
    issue_time: '2026-12-21T02:20:00Z', step: '0 days 01:00:00',
    values: [3, 4, 5, 6].map((h) => ({ ts: `2026-12-21T0${h}:00:00Z`, p10: h - 1, p50: h, p90: h + 1 })),
  } as unknown as Parameters<typeof ahead>[0];
  const got = ahead(run, { ts: '2026-12-21T04:00:00Z', v: 9 }, 3600)!;
  expect(got.ts.map((x) => x.slice(11, 13))).toEqual(['04', '05', '06']);
  expect([got.value, got.min, got.max]).toEqual([[9, 5, 6], [9, 4, 5], [9, 6, 7]]);
  expect(got.from).toBe('2026-12-21T04:00:00Z');
  // the weather model speaks of another point: it is not tied to what was measured here
  expect(ahead(run, { ts: '2026-12-21T04:00:00Z', v: 9 }, 3600, false)!.value).toEqual([5, 6]);
  expect(ahead(run, { ts: '2026-12-21T06:00:00Z', v: 9 }, 3600)).toBeUndefined();

  const small = after({ series_id: 1, past: [1, 2, 3, null, null], p10: [null, 0, 0, null, 4], p50: [null, 8, 8, null, 5], p90: [null, 9, 9, null, 6] });
  expect(small).toEqual({ last: 2, p10: [null, null, 3, null, 4], p50: [null, null, 3, null, 5], p90: [null, null, 3, null, 6] });
});

test.each([
  [{ behind: 0, readings: null }, null, /band|chart above/, /starts from/],
  [{ behind: 1, readings: null }, null, /starts from the daily mean of 21 Dec 2026/, /first hours/],
  [{ behind: 0, readings: 6 }, null, /starts from the first hours of 21 Dec 2026.*\(measurements: 6\)/, /daily mean/],
  [null, { known: 5, needed: 25 }, /^No forecast, since there are too few measurements: 5 whole days/, /issued 23/],
  [null, { known: null, needed: null }, /^No forecast, last measurement: 21 Dec 2026/, /too few/],
])('a daily forecast says from which day it starts, or why there is none (%j, %j)', async (start, out, there, absent) => {
  const issue_time = '2026-12-23T08:20:00Z';
  const step = '1 days 00:00:00';
  stubApi({
    ...BASE,
    'GET /api/v1/series/2': { body: { ...SERIES, latest: LATEST, attribution: [CREDIT], meta: {} } },
    'GET /api/v1/series/2/data': { body: DATA },
    'GET /api/v1/series/2/rules': { body: { series_id: 2, items: [] } },
    'GET /api/v1/series/2/forecast': {
      body: {
        series_id: 2, group: 'groundwater', model: 'groundwater_mix', models: ['groundwater_mix'], reference: 'seasonal_naive', evaluation: [],
        forecast: start && {
          issue_time, version: '1', kind: 'statistical', step, start: { ts: '2026-12-21T00:00:00Z', ...start },
          values: [{ ts: '2026-12-24T00:00:00Z', p10: 3, p50: 3.2, p90: 3.5 }],
        },
        left_out: out && { issue_time, step, last_ts: '2026-12-21T05:00:00Z', ...out },
      },
    },
  });
  await renderApp('/series/2');
  const part = within(await screen.findByRole('region', { name: 'Forecast' }));
  expect(part.getByText(there)).toBeInTheDocument();
  expect(part.queryByText(absent)).not.toBeInTheDocument();
});

test('a series that nothing forecasts says nothing about forecasts', async () => {
  stubApi({
    ...BASE,
    'GET /api/v1/series/2': { body: { ...SERIES, latest: LATEST, attribution: [CREDIT], meta: {} } },
    'GET /api/v1/series/2/data': { body: DATA },
    'GET /api/v1/series/2/rules': { body: { series_id: 2, items: [] } },
    'GET /api/v1/series/2/forecast': { body: { series_id: 2, group: null, model: null, models: [], reference: 'seasonal_naive', forecast: null, evaluation: [] } },
  });
  await renderApp('/series/2');
  expect(await screen.findByTestId('chart')).toBeInTheDocument();
  expect(screen.queryByRole('region', { name: 'Forecast' })).not.toBeInTheDocument();
});

test('a place shows what is measured there by quantity, with the latest value, and what happened nearby', async () => {
  const hourly = { ...SERIES, series_id: 7, period_s: 3600, time_label: 'period_end', last_ts: '2026-12-20T10:00:00Z', latest: { ts: '2026-12-20T10:00:00Z', value: 12.5 } };
  const calls = stubApi({
    ...BASE,
    'GET /api/v1/entities/1049': {
      body: {
        entity_id: 1049, type: 'monitoring_station', name: 'Bača pri Modreju', lon: 13.77555, lat: 46.15559, geom_quality: 'approximate',
        access_class: 'public', attrs: { water_body: 'Bača', country: 'IT' }, xrefs: [{ scheme: 'arso_hydro', code: '8500' }],
        relations: [{ type: 'upstream_of', direction: 'out', entity_id: 5, entity_type: 'monitoring_station', name: 'Idrijca' }],
        series: [{ ...SERIES, latest: LATEST }, hourly], attribution: [CREDIT],
      },
    },
    'GET /api/v1/series/7/data': { body: { ...DATA, series_id: 7 } },
    'GET /api/v1/series/2/data': { body: DATA },
    'GET /api/v1/events': { body: { items: [{ event_id: 1, type: 'earthquake', source: 'arso_potresi', t_start: '2026-12-19T08:00:00Z', magnitude: 2.1, attrs: {}, ext_id: 'x', geom_quality: 'exact', first_seen: '2026-12-19T08:05:00Z', last_seen: '2026-12-19T08:05:00Z' }], attribution: [] } },
  });
  await renderApp('/entities/1049');
  expect(await screen.findByRole('heading', { level: 1, name: 'Bača pri Modreju' })).toBeInTheDocument();
  expect(screen.getByText('Bača')).toBeInTheDocument(); // the river, which the name of a gauge need not say
  expect(screen.getByText('Italy')).toBeInTheDocument();
  expect(screen.getByText('approximate')).toBeInTheDocument(); // a position that is not exact stays marked
  expect(screen.getByRole('link', { name: 'Idrijca' })).toHaveAttribute('href', '/entities/5');
  const card = screen.getByRole('heading', { level: 3, name: 'Discharge' }).closest('div')!.parentElement!;
  const rows = within(card).getAllByRole('row');
  expect(rows[0]).toHaveTextContent('mean, 1 h'); // the newest and finest series first
  expect(rows[0]).toHaveTextContent('12.5 m³/s');
  expect(rows[1]).toHaveTextContent('3.25 m³/s31 Dec 2024');
  expect(await screen.findByTestId('chart')).toHaveTextContent('Bača pri Modreju: Discharge'); // its chart is open
  expect(calls.some((c) => c.url.includes('/series/7/data'))).toBe(true);
  expect(calls.some((c) => c.url.includes('/series/2/data'))).toBe(false);
  expect((await screen.findAllByText('earthquake M 2.1'))[0]).toBeInTheDocument();
  // (the menu asks for the incidents of the day, without a box)
  expect(calls.map((c) => new URL(c.url)).filter((u) => u.pathname.endsWith('/events')).map((u) => u.searchParams.get('bbox'))).toContain('13.6756,46.0856,13.8756,46.2256');
});

test('a place that its register no longer has says since when, and its page stays', async () => {
  stubApi({
    ...BASE,
    'GET /api/v1/entities/77': {
      body: {
        entity_id: 77, type: 'pharmacy', name: 'Lekarna Dol', lon: 14.5, lat: 46, geom_quality: 'exact', valid_to: '2027-01-27',
        access_class: 'public', attrs: {}, xrefs: [], relations: [], series: [], attribution: [],
      },
    },
    'GET /api/v1/events': { body: { items: [], attribution: [] } },
  });
  await renderApp('/entities/77');
  expect(await screen.findByRole('heading', { level: 1, name: 'Lekarna Dol' })).toBeInTheDocument();
  expect(screen.getByRole('note')).toHaveTextContent(/^No longer in the register since .*27.* Jan.* 2027\.$/);
});

test('a fuel station that is gone names the day of its last price', async () => {
  stubApi({
    ...BASE,
    'GET /api/v1/entities/78': {
      body: {
        entity_id: 78, type: 'fuel_station', name: 'Servis Dol', lon: 14.5, lat: 46, geom_quality: 'exact', valid_to: '2026-11-25',
        access_class: 'public', attrs: {}, xrefs: [], relations: [], series: [], attribution: [],
      },
    },
    'GET /api/v1/events': { body: { items: [], attribution: [] } },
  });
  await renderApp('/entities/78');
  expect(await screen.findByRole('heading', { level: 1, name: 'Servis Dol' })).toBeInTheDocument();
  expect(screen.getByRole('note')).toHaveTextContent(/^Closed or no longer on the list of stations\. Last price: .*25.* Nov.* 2026\.$/);
});

function machine(name: string, role: string, now: number, more: object = {}) {
  return {
    name, role, here: role === 'sentinel', answered: now - 60, error: null, age_s: 12, started: now - 86_400, clock_offset_s: 0.3,
    facts: { host: name, system: 'Windows-11', processor: 'Xeon Gold', cores: 16, cores_physical: 8, memory_bytes: 128e9, boot: now - 3 * 86_400, python: '3.12' },
    sample: {
      at: now, cpu_pct: 37, load: null, cpu_temp_c: null, memory_vm: 32e9,
      gpus: [{ name: 'RTX 2080 Ti', gpu_pct: 7, memory_used: 2 * 2 ** 30, memory_total: 11 * 2 ** 30, temp_c: 86, power_w: 38, power_limit_w: 260 }],
      memory_used: 64e9, memory_pct: 50, swap_pct: 1,
      disks: [
        { mount: 'D:\\', total: 4e12, used: 3.9e12, free: 0.04e12, data: true },
        { mount: 'C:\\', total: 1e12, used: 0.3e12, free: 0.7e12, data: false },
        { mount: 'E:\\', total: 8e12, used: 2e12, free: 6e12, data: false },
      ],
      processes: [{ job: 'nap', pid: 4711, rss: 250e6, cpu_pct: 3, threads: 4, children: 1, started: now - 7200 }],
      others: [{ pid: 999, command: 'soca_fm.store.loader backfill --source eea_aq', rss: 900e6, cpu_pct: 40, started: now - 600 }],
      top: [{ name: 'vmmemWSL', pid: 1, rss: 20e9 }],
    },
    history: [[now - 600, 20, 49, 41, null], [now - 300, 30, 50, 40, null], [now, 37, 50, 40, null]],
    services: {
      nap: { title: 'NAP traffic', group: 'live', kind: 'loop', every: 15, critical: true, limits: { counters: 30, fcd: 30 } },
      lightning: { title: 'Lightning', group: 'live', kind: 'every', every: 60 },
      loader: { title: 'Loader', group: 'system', kind: 'loop', every: 1 },
    },
    jobs: {
      nap: { state: 'running', health: 'warning', last_write: now - 600, feeds: { counters: now - 600, fcd: now - 7200 } },
      lightning: { state: 'idle', health: 'ok', last_write: now - 300 },
      loader: { state: 'running', health: 'ok' },
    },
    alerts: [{ key: 'job:nap', level: 'warning', title: 'nap: no new data in 1 of 2 feeds', text: 'fcd', since: now - 3600 }],
    runs: { lightning: [[now - 3900, now - 3800, 0, 0, 2, 100], [now - 300, now - 290, 0, 1, 2, 90]] },
    ...more,
  };
}

function operations(now: number) {
  const backup = machine('atena', 'atena', now, {
    error: 'ssh exit 255: timed out', age_s: 900, sample: null, history: [], facts: null, runs: {},
    services: { nap: { title: 'NAP traffic', group: 'live', kind: 'loop', every: 15 } },
    jobs: { nap: { state: 'standby', standby: true, health: 'ok' } }, alerts: [],
  });
  return {
    now,
    machines: [machine('sentinel', 'sentinel', now), backup],
    database: { version: '17.2', extensions: { timescaledb: '2.32.3', postgis: '3.7.0' }, size_bytes: 150e9, connections: 12, max_connections: 100, started: new Date((now - 86_400) * 1000).toISOString(), last_loaded: new Date().toISOString(), loader_lag_s: 20 },
  };
}

test('an operator sees both machines with every disk, the database and the open problems', async () => {
  const now = Date.now() / 1000;
  stubApi({ ...BASE, 'GET /api/v1/auth/me': { body: person('operator') }, 'GET /api/v1/ops/machines': { body: operations(now) } });
  await renderApp('/ops/machines');
  expect(await screen.findByText('nap: no new data in 1 of 2 feeds')).toBeInTheDocument();
  const sentinel = screen.getByRole('article', { name: 'sentinel' });
  for (const disk of ['Disk D:\\', 'Disk C:\\', 'Disk E:\\']) expect(within(sentinel).getByText(disk)).toBeInTheDocument();
  expect(within(sentinel).getByText('40 GB free')).toBeInTheDocument(); // the data disk under 50 GB
  expect(within(sentinel).getByText('too high')).toBeInTheDocument(); // said in words, not by colour alone
  expect(within(sentinel).getByText('supervisor running')).toBeInTheDocument();
  expect(within(sentinel).getByRole('img', { name: /Processor, 24 h over the last day/ })).toBeInTheDocument();
  const atena = screen.getByRole('article', { name: 'atena' });
  expect(within(atena).getByText(/ssh exit 255: timed out/)).toBeInTheDocument();
  expect(within(atena).getByText(/last record/)).toBeInTheDocument();
  expect(within(screen.getByRole('article', { name: 'Database' })).getByText('150 GB')).toBeInTheDocument();
  expect(within(sentinel).getByText('RTX 2080 Ti, 11 GB')).toBeInTheDocument();
  expect(within(sentinel).getByText(/29.8 GB in WSL/)).toBeInTheDocument();
  expect(within(sentinel).getByRole('meter', { name: 'GPU temperature' })).toHaveAttribute('aria-valuenow', '86');
  expect(within(sentinel).queryByText('Processor temperature')).not.toBeInTheDocument(); // Windows does not tell it
  expect(screen.getByText('PostgreSQL with TimescaleDB and PostGIS')).toBeInTheDocument();
  expect(within(screen.getByRole('navigation', { name: 'Operations' })).getByRole('link', { name: 'Live services' })).toBeInTheDocument();
});

test('the live services side by side on both machines; a row opens its log', async () => {
  const now = Date.now() / 1000;
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ops/machines': { body: operations(now) },
    'GET /api/v1/ops/jobs/nap/log': { body: { job: 'nap', lines: ['12:00:01 INFO polled'] } },
  });
  await renderApp('/ops/live');
  expect(await screen.findByText('1 of 2 live services are healthy. A row opens the end of its log.')).toBeInTheDocument();
  const rows = screen.getAllByRole('button', { expanded: false }).filter((b) => b.className.includes('boardRow'));
  expect(rows[0]).toHaveTextContent('NAP traffic'); // the unhealthy first
  expect(rows[0]).toHaveTextContent('a gap is lost for good');
  expect(rows[0]).toHaveTextContent('standby'); // on atena
  expect(rows[0]).toHaveTextContent('fcd 2 hours ago'); // only the late feed by name
  expect(rows[0]).not.toHaveTextContent('counters');
  expect(rows[1]).toHaveTextContent('not run here'); // lightning is not on atena
  expect(within(rows[1]!).getByRole('img', { name: 'The last 2 runs; 1 with errors' })).toBeInTheDocument();
  await userEvent.click(rows[0]!);
  expect(await screen.findByText(/12:00:01 INFO polled/)).toBeInTheDocument();
  // the log opens under its row, and closes with it
  expect(rows[0]).toHaveAttribute('aria-expanded', 'true');
  expect(rows[0]!.nextElementSibling).toHaveTextContent('12:00:01 INFO polled');
  await userEvent.click(rows[0]!);
  expect(screen.queryByText(/12:00:01 INFO polled/)).not.toBeInTheDocument();
});

test('the processes of each machine, also those started by hand', async () => {
  const now = Date.now() / 1000;
  stubApi({ ...BASE, 'GET /api/v1/auth/me': { body: person('operator') }, 'GET /api/v1/ops/machines': { body: operations(now) } });
  await renderApp('/ops/processes');
  const jobs = await screen.findByRole('table', { name: 'Processes of the jobs on sentinel' });
  expect(within(jobs).getByText('4711').closest('tr')).toHaveTextContent('238 MB');
  expect(screen.getByText('soca_fm.store.loader backfill --source eea_aq')).toBeInTheDocument();
  expect(screen.getByText('vmmemWSL')).toBeInTheDocument();
  expect(screen.getByText(/has not written one/)).toBeInTheDocument(); // atena without a record
});

test('an operator sees the jobs and a log, and the loader; the navigation offers the pages to operators only', async () => {
  const now = Date.now() / 1000;
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ops/jobs': {
      body: {
        age_s: 400, now, host: 'collector', role: 'main', free_gb: 512.4, runs: {}, solved: [],
        services: { nap: { title: 'NAP traffic', group: 'live' }, loader: { title: 'Loader', group: 'system' } },
        jobs: { nap: { state: 'running', health: 'warning', last_ok: now - 7200 }, loader: { state: 'idle', health: 'ok', last_ok: now - 60 } },
        downloads: { 'eobs --all': { job: 'dl_eobs', state: 'waiting', plan: { done: 25, total: 100 }, next: now + 600 } },
        alerts: { open: [{ level: 'warning', title: 'nap: no new data in 1 of 4 feeds', text: 'counters', since: now - 3600, job: 'nap' }] },
      },
    },
    'GET /api/v1/ops/ingest': {
      body: {
        last_loaded: new Date().toISOString(), loader_lag_s: 20,
        sources: [{ source: 'nap', files: 96, rows_loaded: 123456, failed: 2, last_loaded: new Date().toISOString() }],
        files: [{ file_id: 9, path: 'raw/nap/x.parquet', source: 'nap', status: 'failed', error: 'not a table', loaded_at: new Date().toISOString() }],
      },
    },
    'GET /api/v1/ops/jobs/nap/log': { body: { job: 'nap', lines: ['12:00:01 INFO polled', '12:15:01 WARNING slow'] } },
  });
  await renderApp('/ops/jobs');
  expect(await screen.findByText('nap: no new data in 1 of 4 feeds')).toBeInTheDocument();
  expect(screen.getByText(/older than expected/)).toBeInTheDocument(); // the supervisor's record itself is old
  expect(screen.getByText('512')).toBeInTheDocument();
  const row = screen.getByText('NAP traffic').closest('tr')!;
  expect(row).toHaveTextContent('running');
  expect(row).toHaveTextContent('2 hours ago');
  expect(screen.queryByText('eobs --all')).not.toBeInTheDocument(); // the downloads have a page of their own
  await userEvent.click(within(row).getByRole('button', { name: 'Log' }));
  expect(await screen.findByText(/12:15:01 WARNING slow/)).toBeInTheDocument();
  expect(within(screen.getByRole('navigation', { name: 'Main menu' })).getByRole('link', { name: 'Operations' })).toBeInTheDocument();
  await userEvent.click(screen.getByRole('link', { name: 'Loader' }));
  expect(await screen.findByText('not a table')).toBeInTheDocument();
  expect(screen.getByText('123,456')).toBeInTheDocument();
});

test('the downloads of history: what is missing by year, why one waits, and what is finished', async () => {
  const now = Date.now() / 1000;
  const parts = { total: 0, here: 0, missing: 0, open: 0, empty: 0, undated: 0, open_here: 0, as_of: null };
  const one = {
    lane: 'a', group: 'unfinished', activity: 'queued', stuck: false, why: null, since: null, until: null, behind: null, last_error: null,
    failed: false, plan_error: null, last_part: null, last_run: null, parts: null, years: [], per_hour_day: null, per_hour_lately: null, ends_from: null, ends_to: null,
  };
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ops/history': {
      body: {
        now, age_s: 5, planned_at: now - 600,
        downloads: [
          {
            ...one, source: 'arso_meteo', job: 'dl_arso_meteo_dataset_monthly', command: 'arso_meteo --dataset monthly', activity: 'working', last_part: now - 300,
            parts: { ...parts, total: 1000, here: 300, missing: 640, open: 40, empty: 20 },
            years: [
              { year: 2013, total: 380, here: 380, missing: 0, open: 0, empty: 0 },
              { year: 2014, total: 380, here: 212, missing: 168, open: 0, empty: 0 },
              { year: 2015, total: 40, here: 0, missing: 0, open: 40, empty: 0 },
            ],
            per_hour_day: 1, per_hour_lately: 6, ends_from: now + 5 * 86400, ends_to: now + 27 * 86400,
          },
          { ...one, source: 'arso_hydro', job: 'dl_arso_hydro_mode_recent', command: 'arso_hydro --mode recent', activity: 'turn', behind: 'dl_arso_meteo_dataset_monthly', since: now - 90000, parts: { ...parts, total: 10, here: 4, missing: 6, undated: 10 } },
          { ...one, source: 'gee', job: 'dl_new', command: 'gee --products new', activity: 'retry', stuck: true, until: now + 3600, last_error: 'quota used up' },
          { ...one, source: 'eobs', job: 'dl_eobs', command: 'eobs', group: 'finished', activity: null, failed: true, last_error: '2 chunk(s) failed', parts: { ...parts, total: 9, here: 8, empty: 1 }, years: [{ year: 1950, total: 9, here: 8, missing: 0, open: 0, empty: 1 }] },
          { ...one, source: 'eea_aq', job: 'dl_eea_aq_datasets_1_2_3', command: 'eea_aq --datasets 1,2,3', group: 'unknown', activity: null },
        ],
      },
    },
  });
  await renderApp('/ops/history');
  const meteo = await screen.findByRole('article', { name: 'ARSO, weather archive' });
  expect(meteo).toHaveTextContent('640 of 1,000 parts missing (33.3 % done)'); // 320 of the 960 that are closed
  expect(meteo).toHaveTextContent('missing: 2014');
  expect(meteo).toHaveTextContent('Parts per hour: 6 in the last 3 hours, 1 over the last day. At these speeds it ends between');
  const strip = within(meteo).getByRole('slider', { name: 'Monthly values: parts by year' });
  await userEvent.tab();
  strip.focus();
  await userEvent.keyboard('{ArrowRight}');
  expect(strip).toHaveAttribute('aria-valuetext', '2014: 212 of 380 parts here, 168 missing');
  await userEvent.keyboard('{End}');
  expect(strip).toHaveAttribute('aria-valuetext', '2015: 0 of 40 parts here, 40 not closed yet');
  const hydro = screen.getByRole('article', { name: 'ARSO, rivers and groundwater' });
  expect(hydro).toHaveTextContent('waiting for its turn, behind ARSO, weather archive: Monthly values, since');
  expect(within(hydro).queryByRole('slider')).not.toBeInTheDocument(); // stations have no year
  const gee = screen.getByRole('article', { name: 'Satellites (Earth Engine)' });
  expect(gee).toHaveTextContent('Stuck: waiting before the next attempt, next attempt');
  expect(gee).toHaveTextContent('Last error: quota used up');
  expect(screen.getByText('Daily gridded weather').closest('tr')).toHaveTextContent('Its last run ended with an error: 2 chunk(s) failed');
  expect(screen.getByRole('heading', { name: 'Progress not known' })).toBeInTheDocument();
  expect(screen.getByText('Measurements of all stations').closest('tr')).toHaveTextContent('not recorded');
});

test('nobody is not offered the operations page', async () => {
  stubApi({ ...READER, 'GET /api/v1/sources': { body: { items: [] } }, 'GET /api/v1/catalogue': { body: { groups: [] } } });
  await renderApp('/catalogue');
  await screen.findAllByText('No data');
  const nav = within(screen.getByRole('navigation'));
  expect(nav.getByRole('link', { name: 'Catalogue' })).toBeInTheDocument();
  expect(nav.queryByRole('link', { name: 'Operations' })).not.toBeInTheDocument();
});

test('both languages have the same texts', () => {
  const keys = (node: object, prefix = ''): string[] =>
    Object.entries(node).flatMap(([key, value]) =>
      typeof value === 'object' ? keys(value as object, `${prefix}${key}.`) : [`${prefix}${key}`],
    );
  // plural forms differ by language (Slovenian has four): compare without them
  const plain = (all: string[]) => [...new Set(all.map((key) => key.replace(/_(one|two|few|other)$/, '')))].sort();
  expect(plain(keys(sl))).toEqual(plain(keys(en)));
});

test('the map shows measured places first, filters them, and opens a place beside the map', async () => {
  localStorage.removeItem('soca-map-off');
  const site = (id: number, name: string, kind: string, source: string, last: string | null) => ({
    entity_id: id, name, type: 'monitoring_station', lon: 14.5 + id / 10, lat: 46, n_series: 2, last_ts: last,
    groups: [{ kind, source, n: 2 }],
  });
  stubApi({
    ...BASE,
    'GET /api/v1/sources': {
      body: {
        items: [
          { ...SOURCE, n_series: 2, n_obs: 10 },
          { ...SOURCE, name: 'open_meteo', title: 'Open-Meteo', domain: 'nwp', n_series: 2, n_obs: 10 },
        ],
      },
    },
    'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [], bands: [] } },
    'GET /api/v1/map/sites': {
      body: {
        sites: [
          site(5, 'Kamnik', 'measured', 'arso_hydro', new Date().toISOString()),
          site(2, 'Old gauge', 'measured', 'arso_hydro', '1990-01-01T00:00:00Z'),
          site(3, 'Grid point', 'forecast', 'open_meteo', new Date().toISOString()),
        ],
        unplaced: [{ ...site(1, 'Litija', 'measured', 'arso_hydro', null), lon: null, lat: null }],
      },
    },
    'GET /api/v1/events/types': { body: { items: [{ code: 'lightning', parent: null, name: 'Lightning' }] } },
    'GET /api/v1/events/summary': {
      body: { start: '2026-12-20T00:00:00Z', end: '2026-12-21T00:00:00Z', cell_deg: 0.05, by_hour: [], cells: [] },
    },
    'GET /api/v1/entities/1': {
      body: {
        entity_id: 1, name: 'Litija', type: 'monitoring_station', lon: 14.8, lat: 46.06, geom_quality: 'exact',
        access_class: 'public', attrs: {}, xrefs: [], relations: [], attribution: [], geometry: null,
        series: [{ ...SERIES, entity_id: 1, latest: LATEST }],
      },
    },
    'GET /api/v1/series/2/data': { body: DATA },
    'GET /api/v1/alerts': {
      body: {
        items: [
          {
            alert_id: 7, class: 'hazard', level: 'alarm', state: 'open', rule: 'high_water_3', series_id: 2, entity_id: 1,
            subject: 'series:2', title: 'Litija: Discharge above the third high-water level', opened_at: new Date().toISOString(),
            last_value: 1250, threshold: 1180, unit: 'm3/s', place: 'Litija', lon: 14.8, lat: 46.06, label: 'third', evidence: {},
          },
        ],
        next: null,
        attribution: [],
      },
    },
  });
  await renderApp('/map');
  // models stay off until chosen: two measured places of three
  expect(await screen.findByText('2 places on the map')).toBeInTheDocument();
  expect(within(screen.getByTestId('dots')).queryByText('Grid point')).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole('checkbox', { name: 'Live only (2)' }));
  expect(screen.getByText('1 place on the map')).toBeInTheDocument();
  await userEvent.type(screen.getByRole('searchbox', { name: 'Search places' }), 'zzz');
  expect(screen.getByText('0 places on the map')).toBeInTheDocument();
  await userEvent.clear(screen.getByRole('searchbox', { name: 'Search places' }));
  // the places on the map are also a list, for the keyboard
  await userEvent.click(screen.getByText('The places shown, as a list'));
  expect(screen.getAllByRole('button', { name: /Litija/ }).length).toBeGreaterThan(0);
  // open warnings are listed beside the map, with their level in words
  await userEvent.click(screen.getByRole('checkbox', { name: /Live only/ }));
  const warning = await screen.findByRole('button', { name: /Litija: Discharge above the third high-water level/ });
  expect(warning).toHaveTextContent('Alarm');
  // a place without a position is listed below the tree and opens beside the map
  await userEvent.click(screen.getByRole('button', { name: /^Litija\s*\d/ }));
  const drawer = await screen.findByRole('complementary', { name: 'Place' });
  expect(await within(drawer).findByRole('heading', { name: 'Litija' })).toBeInTheDocument();
  expect(within(drawer).getByRole('link', { name: 'Open the series' })).toHaveAttribute('href', '/series/2');
  // the layers panel can be minimized and brought back
  await userEvent.click(screen.getByRole('button', { name: 'Minimize the layers' }));
  expect(screen.queryByRole('complementary', { name: 'Layers' })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', { name: 'Expand the layers' }));
  expect(screen.getByRole('complementary', { name: 'Layers' })).toBeInTheDocument();
});

test('a weather station of a source of waters is a layer under the weather, apart from its gauges', async () => {
  localStorage.removeItem('soca-map-off');
  const site = (id: number, name: string, domain: string | null) => ({
    entity_id: id, name, type: 'monitoring_station', lon: 13.5, lat: 46, n_series: 2, last_ts: new Date().toISOString(),
    groups: [{ kind: 'measured', source: 'pc_fvg', n: 2, domain }],
  });
  stubApi({
    ...BASE,
    'GET /api/v1/sources': { body: { items: [{ ...SOURCE, name: 'pc_fvg', title: 'Rivers across the border', domain: 'hydro' }] } },
    'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [], bands: [] } },
    'GET /api/v1/map/sites': { body: { sites: [site(1, 'Gauge', null), site(2, 'Hill', 'meteo'), site(3, 'Valley', 'meteo')], unplaced: [] } },
    'GET /api/v1/events/types': { body: { items: [] } },
    'GET /api/v1/events/summary': { body: { start: '2026-12-20T00:00:00Z', end: '2026-12-21T00:00:00Z', cell_deg: 0.05, by_hour: [], cells: [] } },
    'GET /api/v1/alerts': { body: { items: [], next: null, attribution: [] } },
  });
  await renderApp('/map');
  expect(await screen.findByText('3 places on the map')).toBeInTheDocument();
  const field = (name: string) => screen.getByRole('checkbox', { name }).closest('li')!;
  expect(within(field('Water')).getByRole('checkbox', { name: /^Rivers and sea across the border \(Friuli\)\s*1$/ })).toBeChecked();
  const weather = within(field('Weather')).getByRole('checkbox', { name: /^Weather across the border \(Friuli\)\s*2$/ });
  await userEvent.click(weather); // each is switched by itself
  expect(screen.getByText('1 place on the map')).toBeInTheDocument();
});

test('radioactivity is a group of its own on the map, with its stations counted by level', async () => {
  localStorage.removeItem('soca-map-off');
  const now = new Date().toISOString();
  const site = (id: number, name: string) => ({
    entity_id: id, name, type: 'monitoring_station', lon: 14.5 + id / 10, lat: 46, n_series: 1, last_ts: now,
    groups: [{ kind: 'measured', source: 'radioaktivnost', n: 1 }],
  });
  const reading = (id: number, value: number, age_s = 600) => ({
    entity_id: id, name: `S${id}`, type: 'monitoring_station', lon: 14.5, lat: 46, series_id: id, official: true,
    ts: now, age_s, value, unit: 'nSv/h', alert_level: null,
  });
  stubApi({
    ...BASE,
    'GET /api/v1/sources': {
      body: { items: [{ ...SOURCE, name: 'radioaktivnost', title: 'URSJV early-warning network: gamma dose rate', domain: 'environment' }] },
    },
    'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [], bands: [] } },
    'GET /api/v1/map/sites': { body: { sites: [site(1, 'Iskrba'), site(2, 'Brinje'), site(3, 'Celje')], unplaced: [] } },
    'GET /api/v1/latest': {
      body: { quantity: 'dose_rate', items: [reading(1, 135.6), reading(2, 260), reading(3, 120, 90_000)], truncated: false, attribution: [] },
    },
    'GET /api/v1/events/types': { body: { items: [] } },
    'GET /api/v1/events/summary': {
      body: { start: now, end: now, cell_deg: 0.05, by_hour: [], cells: [] },
    },
    'GET /api/v1/alerts': { body: { items: [], next: null, attribution: [] } },
  });
  await renderApp('/map');
  expect(await screen.findByRole('checkbox', { name: 'Radioactivity' })).toBeInTheDocument();
  expect(screen.queryByRole('checkbox', { name: 'Air' })).not.toBeInTheDocument();
  expect(screen.getByRole('checkbox', { name: /^Gamma radiation \(URSJV\)/ })).toBeChecked();
  const levels = await screen.findByRole('list', { name: 'Radiation by level' });
  expect(within(levels).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
    'below 250 nSv/h1',
    'warning, from 250 nSv/h1',
    'alarm, from 500 nSv/h0',
    'no reading in the last 6 hours1',
  ]);
});

const ALERT = {
  alert_id: 7, class: 'hazard', level: 'alarm', state: 'open', rule: 'high_water_3', series_id: 2, entity_id: 1,
  subject: 'series:2', title: 'Litija: Discharge above the third high-water level', opened_at: '2026-12-21T06:00:00Z',
  last_value: 1250, threshold: 1180, peak_value: 1302, peak_ts: '2026-12-21T07:30:00Z', unit: 'm3/s', place: 'Litija',
  lon: 14.8, lat: 46.06, label: 'third high-water level', quantity: 'discharge', evidence: {},
  basis: 'ARSO, station-specific high-water thresholds', basis_url: 'https://example.org/hw', text: 'Above 1180 m3/s.',
};

test('the alerts: open ones by level and kind; an operator acknowledges one with a note', async () => {
  const calls = stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/alerts': { body: { items: [ALERT, { ...ALERT, alert_id: 8, subject: 'series:5', series_id: 5, level: 'warning', title: 'Hrastnik: Discharge above the first high-water level' }], next: null, attribution: [CREDIT] } },
    'POST /api/v1/alerts/7/ack': { body: { ...ALERT, state: 'acknowledged', acknowledged_at: '2026-12-21T08:00:00Z' } },
  });
  const { router } = await renderApp('/alerts');
  expect(await screen.findByText('2 alerts')).toBeInTheDocument();
  // the menu counts the open warnings, red when one is an alarm
  expect(within(screen.getByRole('navigation')).getByRole('link', { name: /Alerts/ })).toHaveTextContent('2');
  // an operator is shown the values that look wrong too, and not every silent sensor
  expect(calls.some((c) => new URL(c.url).searchParams.getAll('class').join() === 'hazard,values')).toBe(true);
  // filters are in the address, and ask the API
  await userEvent.click(screen.getByRole('button', { name: 'Alarms' }));
  expect(router.state.location.search).toBe('?level=alarm');
  await vi.waitFor(() => expect(calls.some((c) => new URL(c.url).searchParams.get('min_level') === 'alarm')).toBe(true));
  await userEvent.click(screen.getByRole('button', { name: 'missing data' }));
  await vi.waitFor(() =>
    expect(calls.some((c) => new URL(c.url).searchParams.getAll('class').join() === 'hazard,values,data')).toBe(true),
  );
  // an alert opens to what it is based on, and is acknowledged with a note
  await userEvent.click(screen.getByRole('button', { name: /Litija: Discharge above the third/ }));
  expect(screen.getByRole('link', { name: 'ARSO, station-specific high-water thresholds' })).toHaveAttribute('href', 'https://example.org/hw');
  expect(screen.getByRole('link', { name: 'Show on the map' })).toHaveAttribute('href', '/map?place=1');
  expect(screen.getByText('1,302 m³/s, 21 Dec 2026, 08:30')).toBeInTheDocument();
  await userEvent.type(screen.getByRole('textbox', { name: /Note/ }), 'Called the duty officer');
  await userEvent.click(screen.getByRole('button', { name: 'Acknowledge' }));
  const post = await vi.waitFor(() => {
    const found = calls.find((c) => c.method === 'POST');
    if (!found) throw new Error('not yet');
    return found;
  });
  expect(new URL(post.url).pathname).toBe('/api/v1/alerts/7/ack');
  expect(post.headers.get('X-Requested-With')).toBe('soca');
  expect(await post.clone().json()).toEqual({ note: 'Called the duty officer' });
});

test('somebody who is not an operator sees the hazards only, and acknowledges nothing', async () => {
  const calls = stubApi({ ...BASE, 'GET /api/v1/alerts': { body: { items: [ALERT], next: null, attribution: [] } } });
  await renderApp('/alerts?class=hazard,data,system');
  await userEvent.click(await screen.findByRole('button', { name: /Litija: Discharge above the third/ }));
  expect(screen.queryByRole('button', { name: 'Acknowledge' })).not.toBeInTheDocument();
  expect(screen.queryByRole('group', { name: 'Kind' })).not.toBeInTheDocument();
  // the list is asked for hazards only; /alerts/areas gives nobody anything else
  const lists = calls.filter((c) => new URL(c.url).pathname === '/api/v1/alerts');
  expect(lists.length).toBeGreaterThan(0);
  expect(lists.every((c) => new URL(c.url).searchParams.getAll('class').join() === 'hazard')).toBe(true);
});

test('alerts of one series are one incident, led by the highest', async () => {
  const { incidents } = await import('./pages/AlertsPage');
  const first = { ...ALERT, alert_id: 1, level: 'warning', threshold: 600 };
  const second = { ...ALERT, alert_id: 2, level: 'warning', threshold: 905 };
  const elsewhere = { ...ALERT, alert_id: 3, subject: 'series:9' };
  const closed = { ...ALERT, alert_id: 4, state: 'closed' };
  const out = incidents([first, elsewhere, second, closed] as never);
  expect(out.map((g) => [g.lead.alert_id, g.others.map((o) => o.alert_id)])).toEqual([
    [2, [1]],
    [3, []],
    [4, []],
  ]);
});

test('a wall shows the page alone, larger, says when the data are stale, and goes on to the next page', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    stubApi({
      ...BASE,
      'GET /api/v1/alerts': { body: { items: [ALERT], next: null, attribution: [] } },
      'GET /api/v1/ready': { body: { status: 'ok', database: true, last_loaded: '2026-12-21T01:00:00Z', loader_lag_s: 7200, supervisor_age_s: 5 } },
      'GET /api/v1/map/sites': { body: { sites: [], unplaced: [] } },
      'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [], bands: [] } },
      'GET /api/v1/sources': { body: { items: [] } },
      'GET /api/v1/events/types': { body: { items: [] } },
      'GET /api/v1/events/summary': { body: { cells: [], cell_deg: 0.05, days: 1 } },
    });
    const { router } = await renderApp('/alerts?kiosk=1&cycle=alerts,map&every=15');
    expect(await screen.findByRole('heading', { level: 1, name: 'Alerts' })).toBeInTheDocument();
    expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
    expect(await screen.findByRole('alert')).toHaveTextContent('The data are stale: the newest was loaded 2 hours ago.');
    await vi.advanceTimersByTimeAsync(15_000);
    expect(router.state.location.pathname).toBe('/map');
    expect(router.state.location.search).toBe('?kiosk=1&cycle=alerts%2Cmap&every=15');
  } finally {
    vi.useRealTimers();
  }
});

test('an alert on a sensor says what is wrong with it, never a threshold or a number that is no measurement', async () => {
  const quiet = {
    ...ALERT, class: 'data', level: 'warning', rule: 'stale', quantity: 'pm10', unit: 'ug/m3', threshold: null,
    label: 'no new values', basis: null, basis_url: null, text: 'Newest value: 2026-12-21 03:00 UTC.',
    title: 'Kočevje: PM10: no new values', last_value: 6, peak_value: 6, state: 'closed', closed_at: '2026-12-21T12:00:00Z',
    evidence: { last_value_at: '2026-12-21T03:00:00+00:00', limit_h: 6 },
  };
  const items = [
    quiet,
    { ...quiet, alert_id: 8, rule: 'gap', title: 'Gap', last_value: 0.62, evidence: { values: 9, expected: 24 } },
    { ...quiet, alert_id: 9, rule: 'flatline', title: 'Flat', last_value: 14, evidence: { value: 12.5 } },
    { ...quiet, alert_id: 10, rule: 'range', title: 'Range', last_value: 2000, evidence: { valid_min: 0, valid_max: 1500 } },
    { ...quiet, alert_id: 11, class: 'system', rule: 'scheduler_alarm', title: 'System', subject: 'scheduler:disk', last_value: null, evidence: {} },
  ];
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/alerts': { body: { items, next: null, attribution: [] } },
  });
  await renderApp('/alerts?class=data,system&state=closed');
  const row = await screen.findByRole('button', { name: /Kočevje/ });
  expect(row).toHaveTextContent('Warning, no measurement for 9 hours');
  expect(row.querySelector('[data-shape="sensor"][data-glyph="silent"]')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /Gap/ })).toHaveTextContent('62% of the values of the last day missing');
  expect(screen.getByRole('button', { name: /Flat/ })).toHaveTextContent('the value stays at 12.5 µg/m³');
  expect(screen.getByRole('button', { name: /Range/ })).toHaveTextContent('2,000 µg/m³, more than 1,500 µg/m³ is not possible');
  expect(screen.getByRole('button', { name: /System/ }).querySelector('[data-shape="source"]')).toBeInTheDocument();
  await userEvent.click(row);
  expect(screen.getByText('Last measurement')).toBeInTheDocument();
  expect(screen.queryByText('Highest')).not.toBeInTheDocument(); // hours of silence are no measurement
  expect(document.body).not.toHaveTextContent(/NaN|threshold/);
});

// one warning, and a place inside its area
const WARNED = {
  ...BASE,
  'GET /api/v1/events': {
    body: {
      items: [],
      features: [
        {
          id: 1,
          geometry: { type: 'Polygon', coordinates: [[[15, 46], [16, 46], [16, 47], [15, 47], [15, 46]]] },
          properties: {
            type: 'warning_wind', severity: 1, t_start: '2026-12-01T00:00:00Z', t_end: '2099-12-31T00:00:00Z', lon: 15.5, lat: 46.5,
            first_seen: '2026-12-01T00:00:00Z', attrs: { area: 'X', office: 'x' },
          },
        },
      ],
      attribution: [],
    },
  },
  'GET /api/v1/series/2': { body: { ...SERIES, latest: LATEST, attribution: [CREDIT], meta: {} } },
  'GET /api/v1/series/2/data': { body: DATA },
  'GET /api/v1/series/2/rules': { body: { series_id: 2, items: [] } },
};
const warnedPlace = (attrs: object) => ({
  ...WARNED,
  'GET /api/v1/entities/1049': {
    body: {
      entity_id: 1049, name: 'Test place', type: 'monitoring_station', lon: 15.5, lat: 46.5, geom_quality: 'exact', access_class: 'public',
      attrs, xrefs: [], relations: [], series: [], attribution: [],
    },
  },
});
const HERE = 'Official warnings of ARSO for this place';

const openAt = async (path: string, attrs: object) => {
  const calls = stubApi(warnedPlace(attrs));
  const page = await renderApp(path);
  return { calls, page };
};
const boxShown = async (path: string, attrs: object) => {
  const { page } = await openAt(path, attrs);
  expect(await screen.findByRole('heading', { name: HERE })).toBeInTheDocument();
  page.unmount();
};
/** No box, once the warnings and the place have been asked for and answered. */
const noBox = async (path: string, attrs: object) => {
  const { calls, page } = await openAt(path, attrs);
  await waitFor(() => {
    expect(calls.some((c) => c.url.includes('/api/v1/events?') && c.url.includes('official_warning'))).toBe(true);
    expect(calls.some((c) => c.url.includes('/api/v1/entities/1049'))).toBe(true);
  });
  await act(() => new Promise((done) => setTimeout(done, 100)));
  expect(screen.queryByRole('heading', { name: HERE })).not.toBeInTheDocument();
  page.unmount();
};

test.each(['/entities/1049', '/series/2'])('%s shows no warnings of ARSO abroad, and does in Slovenia or where no country is given', async (path) => {
  await boxShown(path, { country: 'SI' });
  await boxShown(path, {});
  await noBox(path, { country: 'AT' });
});
