import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import en from './i18n/locales/en.json';
import sl from './i18n/locales/sl.json';
import { ANONYMOUS, person, renderApp, stubApi } from './test/app';

vi.mock('./components/TimeChart', () => ({
  default: (props: { label: string; ts: string[] }) => <div data-testid="chart">{`${props.label} ${props.ts.length}`}</div>,
}));

const CREDIT = { source: 'arso_hydro', title: 'ARSO rivers', attribution: 'Vir: ARSO', licence: 'CC BY 4.0', licence_url: 'https://example.org/cc' };
const SERIES = {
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
  name: 'arso_hydro', title: 'ARSO rivers', domain: 'hydro', publisher: 'ARSO', access_class: 'public', n_series: 3250,
  licence: 'CC BY 4.0', licence_url: 'https://example.org/cc', attribution: 'Vir: ARSO', landing_url: 'javascript:alert(1)',
  first_ts: '1940-01-01T00:00:00Z', last_ts: '2024-12-31T00:00:00Z',
};
const BASE = {
  'GET /api/v1/auth/me': { body: ANONYMOUS },
  'GET /api/v1/quantities': { body: { items: [{ code: 'discharge', name: 'Discharge', unit: 'm3/s' }] } },
};

test('the catalogue lists the sources; a search finds places and series', async () => {
  stubApi({
    ...BASE,
    'GET /api/v1/sources': { body: { items: [SOURCE] } },
    'GET /api/v1/entities': { body: { items: [{ entity_id: 1049, type: 'monitoring_station', name: 'Bača pri Modreju', geom_quality: 'exact' }], attribution: [] } },
    'GET /api/v1/series': { body: { items: [SERIES], next: null, attribution: [CREDIT] } },
  });
  const { router } = await renderApp('/catalogue');
  expect(await screen.findByRole('link', { name: 'ARSO rivers' })).toHaveAttribute('href', '/catalogue/sources/arso_hydro');
  expect(screen.getByText('1 Jan 1940 – 31 Dec 2024')).toBeInTheDocument();
  expect(screen.getByText('water')).toBeInTheDocument();

  await userEvent.type(screen.getByRole('searchbox'), 'bača');
  await userEvent.click(screen.getByRole('button', { name: 'Search' }));
  expect(router.state.location.search).toBe('?q=ba%C4%8Da');
  expect(await screen.findByRole('link', { name: 'Bača pri Modreju' })).toHaveAttribute('href', '/entities/1049');
  expect(screen.getByText('monitoring station')).toBeInTheDocument();
  expect(await screen.findByRole('link', { name: 'Discharge' })).toHaveAttribute('href', '/series/2');
  expect(screen.getByText('m³/s')).toBeInTheDocument();
  expect(screen.getByText(/Vir: ARSO/)).toBeInTheDocument();
});

test('a source shows its licence and its series, a page at a time', async () => {
  const calls = stubApi({
    ...BASE,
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

test('a place shows what is measured there by quantity, with the latest value, and what happened nearby', async () => {
  const hourly = { ...SERIES, series_id: 7, period_s: 3600, time_label: 'period_end', last_ts: '2026-12-20T10:00:00Z', latest: { ts: '2026-12-20T10:00:00Z', value: 12.5 } };
  const calls = stubApi({
    ...BASE,
    'GET /api/v1/entities/1049': {
      body: {
        entity_id: 1049, type: 'monitoring_station', name: 'Bača pri Modreju', lon: 13.77555, lat: 46.15559, geom_quality: 'approximate',
        access_class: 'public', attrs: {}, xrefs: [{ scheme: 'arso_hydro', code: '8500' }],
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
  expect(await screen.findByText('earthquake')).toBeInTheDocument();
  expect(new URL(calls.find((c) => c.url.includes('/events'))!.url).searchParams.get('bbox')).toBe('13.6756,46.0856,13.8756,46.2256');
});

test('an operator sees the problems, the jobs and a log; the navigation offers the page to operators only', async () => {
  const now = Date.now() / 1000;
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ops/jobs': {
      body: {
        age_s: 400, now, host: 'collector', role: 'main', free_gb: 512.4, runs: {}, solved: [],
        services: { nap: { title: 'NAP traffic', group: 'live' }, loader: { title: 'Loader', group: 'system' } },
        jobs: { nap: { state: 'running', health: 'warning', last_ok: now - 7200 }, loader: { state: 'idle', health: 'ok', last_ok: now - 60 } },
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
  await renderApp('/ops');
  expect(await screen.findByText('nap: no new data in 1 of 4 feeds')).toBeInTheDocument();
  expect(screen.getByText(/older than expected/)).toBeInTheDocument(); // the supervisor's record itself is old
  expect(screen.getByText('512')).toBeInTheDocument();
  const row = screen.getByText('NAP traffic').closest('tr')!;
  expect(row).toHaveTextContent('running');
  expect(row).toHaveTextContent('2 hours ago');
  expect(await screen.findByText('not a table')).toBeInTheDocument();
  expect(screen.getByText('123,456')).toBeInTheDocument();
  await userEvent.click(within(row).getByRole('button', { name: 'Log' }));
  expect(await screen.findByText(/12:15:01 WARNING slow/)).toBeInTheDocument();
  expect(within(screen.getByRole('navigation')).getByRole('link', { name: 'Operations' })).toBeInTheDocument();
});

test('nobody is not offered the operations page', async () => {
  stubApi({ ...BASE, 'GET /api/v1/sources': { body: { items: [] } } });
  await renderApp('/catalogue');
  await screen.findByText('No data');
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
