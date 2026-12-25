// The page of missing data: numbers made up for the test.
import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import en from './i18n/locales/missing/en.json';
import sl from './i18n/locales/missing/sl.json';
import type { OpsMissingCell } from './api/queries';
import { endOf } from './components/ops/MissingRows';
import { levelOf } from './components/ops/MissingStrip';
import { ANONYMOUS, person, renderApp, stubApi } from './test/app';

const BASE = {
  'GET /api/v1/events': { body: { items: [], next: null, attribution: [] } },
  'GET /api/v1/forecasts/warnings': { body: { items: [], next: null, attribution: [] } },
  'GET /api/v1/auth/me': { body: ANONYMOUS },
  'GET /api/v1/quantities': { body: { items: [] } },
  'GET /api/v1/ops/silent-stations': { body: { stations: [] as object[] } },
};

const cell = (start: string, came: number, due: number, more = {}) => ({
  start, came, due, missing: Math.max(0, due - came), series: 4, short: came < due ? 2 : 0, silent: 0, untold: 0, whole: due > 0 && came === 0 ? 1 : 0, doubtful: 0, hidden: 0, fewer: false, ...more,
});
const starts = ['2026-12-20', '2026-12-21', '2026-12-22', '2026-12-23'];
const row = (source: string, title: string, cells: object[], more = {}) => ({
  source, feed: '', title, first: '2020-01-01T00:00:00Z', last: '2026-12-22T00:00:00Z', live: true, due: 300, missing: 100, complete: false, delay_h: 5, delay_from: 'learned', cells, ...more,
});

test('the share missing decides the colour, under two per cent is complete', () => {
  const of = (came: number, due = 100) => levelOf(cell('2026-12-20', came, due));
  expect([100, 98, 97, 90, 70, 40, 1, 0].map((n) => of(n))).toEqual(['ok', 'ok', 'p1', 'p2', 'p3', 'p4', 'p4', 'none']);
  expect([of(0, 0), levelOf(undefined)]).toEqual(['wait', 'off']);
});

test('a cell ends where the next one begins', () => {
  expect([endOf('2026-12-31', 'day'), endOf('2026-12-28', 'week'), endOf('2026-12-01', 'month'), endOf('2026-01-01', 'year')]).toEqual(['2027-01-01', '2027-01-04', '2027-01-01', '2027-01-01']);
});

test('an operator sees what is missing, cell by cell, and opens a source to its places', async () => {
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ops/missing': {
      body: {
        span: 'month', unit: 'day', starts, counted_at: '2026-12-23T10:00:00Z',
        rows: [
          row('test_gaps', 'test gaps', [cell(starts[0]!, 100, 100), cell(starts[1]!, 0, 100, { why: { code: 'not_run', n: 3, of: 24 } }), cell(starts[2]!, 80, 100, { silent: 1, doubtful: 3 }), cell(starts[3]!, 10, 0)]),
          row('test_old', 'test old', [cell(starts[0]!, 50, 100)], { live: false, delay_h: null, delay_from: 'once' }),
          row('test_whole', 'test whole', [cell(starts[0]!, 100, 100)], { missing: 0, complete: true }),
          row('test_new', 'test new', [], { due: 0, missing: 0, complete: true }),
        ],
        irregular: [{ source: 'test_quakes', feed: '', title: 'test quakes', first: '2020-01-01T00:00:00Z', last: '2026-12-22T00:00:00Z' }],
      },
    },
    'GET /api/v1/ops/missing/test_old': { body: { source: 'test_old', feed: '', title: 'test old', unit: 'day', starts, n_places: 0, cells: [], places: [] } },
    'GET /api/v1/ops/missing/test_gaps': {
      body: {
        source: 'test_gaps', feed: '', title: 'test gaps', unit: 'day', starts, n_places: 1,
        cells: [cell(starts[0]!, 100, 100), cell(starts[3]!, 10, 0)],
        places: [{ place: 7, name: 'Test place', series: 2, missing: 100, cells: [{ start: starts[1], due: 100, came: 0, missing: 100, whole: 1, why: { code: 'not_given', n: null, of: null } }] }],
      },
    },
  });
  await renderApp('/ops/missing');
  const live = await screen.findByRole('region', { name: 'Live sources with something missing' });
  expect(screen.getByText('at least one place brought nothing for a whole day')).toBeInTheDocument();
  const strip = within(live).getByRole('slider', { name: 'test gaps, missing by time' });
  expect(strip).toHaveAttribute('aria-valuetext', expect.stringContaining('not due yet'));
  act(() => strip.focus());
  await userEvent.keyboard('{ArrowLeft}');
  expect(strip.getAttribute('aria-valuetext')).toMatch(/22.*2026: 80 of about 100 values came, 1 place brought nothing, 3 values marked doubtful/);
  await userEvent.keyboard('{ArrowLeft}');
  expect(strip.getAttribute('aria-valuetext')).toContain('0 of about 100 values came. Our download ran 3 of about 24 times.');
  expect(within(live).queryByText('test whole')).not.toBeInTheDocument();
  expect(within(screen.getByRole('region', { name: 'Archives with something missing' })).getByText('test old')).toBeInTheDocument();
  expect(screen.getByText('1 source complete').closest('details')).toHaveTextContent('test whole');
  expect(screen.getByText('Too new to tell').closest('details')).toHaveTextContent('test new');
  expect(screen.getByText('Not judged by time').closest('details')).toHaveTextContent('test quakes');

  await userEvent.click(within(live).getByRole('button', { name: 'test gaps' }));
  expect(await within(live).findByRole('link', { name: 'Test place' })).toHaveAttribute('href', '/entities/7');
  expect(live).toHaveTextContent('usually come about 5 h after the end of a day');
  const place = within(live).getByRole('slider', { name: 'Test place, missing by time' });
  act(() => place.focus());
  await userEvent.keyboard('{Home}');
  expect(place).toHaveAttribute('aria-valuetext', expect.stringContaining('nothing missing'));
  await userEvent.keyboard('{ArrowRight}');
  expect(place).toHaveAttribute('aria-valuetext', expect.stringContaining('they were not in what the provider gave'));
  await userEvent.keyboard('{End}');
  expect(place).toHaveAttribute('aria-valuetext', expect.stringContaining('not due yet')); // no claim where the source itself waits
  await userEvent.click(screen.getByRole('button', { name: 'test old' }));
  expect(await screen.findByText(/This archive is fetched once/)).toBeInTheDocument();
});

test('a year opens to its months, and is forgotten when another span is chosen', async () => {
  const years = ['1990-01-01', '1991-01-01'];
  const months = Array.from({ length: 12 }, (_, i) => `1990-${String(i + 1).padStart(2, '0')}-01`);
  const span = (name: string, unit: string, axis: string[], cells: object[]) => ({
    span: name, unit, starts: axis, counted_at: '2026-12-23T10:00:00Z', rows: [row('test_gaps', '', cells)], irregular: [],
  });
  const asked: string[] = [];
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ops/missing': {
      body: (request: Request) =>
        new URL(request.url).searchParams.get('span') === 'all'
          ? span('all', 'year', years, [cell(years[0]!, 300, 365), cell(years[1]!, 365, 365)])
          : span('month', 'day', starts, [cell(starts[1]!, 50, 100)]),
    },
    'GET /api/v1/ops/missing/test_gaps': { body: (request: Request) => {
      const q = new URL(request.url).searchParams;
      asked.push([q.get('unit'), q.get('since'), q.get('until')].join(' '));
      const near = q.get('unit') === 'month';
      return { source: 'test_gaps', feed: '', title: '', unit: q.get('unit'), starts: near ? months : starts, cells: near ? [cell(months[2]!, 0, 31)] : [], n_places: 0, places: [] };
    } },
  });
  await renderApp('/ops/missing');
  await userEvent.click(await screen.findByRole('button', { name: 'Everything' }));
  const strip = await waitFor(() => {
    const found = screen.getByRole('slider');
    expect(found).toHaveAttribute('aria-valuemax', '1');
    return found;
  });
  act(() => strip.focus());
  await userEvent.keyboard('{Home}{Enter}');
  await waitFor(() => expect(screen.getAllByRole('slider')).toHaveLength(2));
  expect(asked).toEqual(['month 1990-01-01 1991-01-01']);
  const near = screen.getAllByRole('slider')[1]!;
  act(() => near.focus());
  await userEvent.keyboard('{Home}{ArrowRight}{ArrowRight}');
  expect(near).toHaveAttribute('aria-valuetext', 'March 1990: 0 of about 31 values came');

  await userEvent.click(screen.getByRole('button', { name: '31 days' }));
  await waitFor(() => expect(asked).toHaveLength(2));
  expect(asked[1]).toBe('day 2026-12-20 2026-12-24'); // the days of the axis, not the year chosen before
});

test('an archive still being fetched says so, before its first value too, and is not among the complete', async () => {
  const coming = { missing: 0, complete: false, fetching: { missing: 1200, total: 3000, paused: false } };
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ops/missing': {
      body: {
        span: 'month', unit: 'day', starts, counted_at: '2026-12-23T10:00:00Z', irregular: [],
        rows: [
          row('arso_meteo', '', [cell(starts[0]!, 100, 100)], { ...coming, feed: 'daily' }),
          row('arso_meteo', '', [cell(starts[0]!, 100, 100)], { feed: 'halfhourly', missing: 0, complete: true }),
          row('arso_meteo', '', [], { ...coming, feed: 'monthly', due: 0, live: false, first: null, last: null, fetching: { missing: 7, total: 7, paused: true } }),
        ],
      },
    },
  });
  await renderApp('/ops/missing');
  const part = await screen.findByRole('region', { name: 'Archives not yet downloaded in full' });
  expect(within(part).getByRole('button', { name: 'ARSO, weather archive: daily values' })).toBeInTheDocument();
  expect(part).toHaveTextContent('Still being downloaded: 1,200 of 3,000 parts still to come');
  expect(within(part).getByRole('link', { name: 'Still being downloaded' })).toHaveAttribute('href', '/ops/history');
  expect(part).toHaveTextContent('We have paused the download on the server: 7 of 7 parts still to come');
  // nothing to open where nothing has come
  expect(within(part).getByText('ARSO, weather archive: monthly values')).toBeInTheDocument();
  expect(within(part).queryByRole('button', { name: /monthly/ })).not.toBeInTheDocument();
  expect(within(part).getByText('nothing has come yet')).toBeInTheDocument();
  expect(screen.getByText('1 source complete').closest('details')).toHaveTextContent('half-hourly');
  expect(screen.queryByText('Too new to tell')).not.toBeInTheDocument();
});

test('a feed that is one place is told by its source and place, else by its code', async () => {
  const feed = (source: string, feed: string, place: string | null) => row(source, '', [cell(starts[0]!, 50, 100)], { feed, place_name: place });
  const hour = '2026-12-23T08:00:00Z';
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ops/missing': {
      body: {
        span: 'month', unit: 'day', starts, counted_at: '2026-12-23T10:00:00Z', irregular: [],
        rows: [
          feed('sensware', 'test_square', 'Test Square'), feed('sensware', 'test_nameless', null), feed('maribor_air', 'TEST', 'Test Hill (NLZOH)'),
          feed('siwn', 'test_brackets', 'Test (hill)'), feed('posocje', 'tolmin', 'Test Valley'), feed('posocje', 'days', 'Test Valley'),
          feed('nap', 'parking', 'Test Garage'), feed('nap', 'test_new', 'Test Road'), feed('test_unknown', 'a_b', 'Test Place'),
        ],
      },
    },
    'GET /api/v1/ops/missing-hours': {
      body: {
        starts: [hour],
        rows: [{ source: 'sensware', feed: 'test_square', place_name: 'Test Square', due: 2, missing: 1, complete: false, cells: [{ start: hour, due: 2, came: 1, missing: 1, series: 1, short: 1, silent: 0 }] }],
      },
    },
  });
  await renderApp('/ops/missing');
  const live = await screen.findByRole('region', { name: 'Live sources with something missing' });
  expect(within(live).getAllByRole('button').map((b) => b.textContent)).toEqual([
    'Stations of towns (SensWare): Test Square', 'sensware: test nameless', `${en.source.maribor_air}: Test Hill`,
    `${en.source.siwn}: Test (hill)`, `${en.source.posocje}: Test Valley`, `${en.source.posocje}: Test Valley (by day)`,
    en.source.nap.parking, 'nap: test new', 'test unknown: a b',
  ]);
  await userEvent.click(screen.getByRole('button', { name: '24 hours' }));
  expect(await screen.findByRole('button', { name: 'Stations of towns (SensWare): Test Square' })).toBeInTheDocument();
});

test('before the first count the page says so', async () => {
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ops/missing': { body: { span: 'month', unit: 'day', starts, counted_at: null, rows: [], irregular: [] } },
  });
  await renderApp('/ops/missing');
  expect(await screen.findByText(/Nothing has been counted yet/)).toBeInTheDocument();
});

test('every source has a name in both languages', () => {
  const names = (words: object): string[] => Object.entries(words).flatMap(([k, v]) => (typeof v === 'string' ? [k] : names(v as object).map((x) => `${k}.${x}`)));
  expect(names(sl.source)).toEqual(names(en.source));
});

test('every reason the API can give has its words', () => {
  const codes = ['failed', 'not_asked', 'not_given', 'not_in_files', 'not_loaded', 'not_run', 'unknown', 'unreadable'] satisfies NonNullable<OpsMissingCell['why']>['code'][];
  expect(Object.keys(en.why).sort()).toEqual(codes);
  expect(Object.keys(sl.why).sort()).toEqual(codes);
});

const SERIES = {
  key: 'x', source: 'test_gaps', entity_id: 7, name: null, quantity: 'discharge', variable: 'q', unit: 'm3/s', statistic: 'mean', period_s: 3600,
  time_label: 'period_end', time_source: 'feed', kind: 'measured', official: true, access_class: 'public', first_ts: null, last_ts: null, n_obs: 0, latest: null,
};
const PLACE = {
  ...BASE,
  'GET /api/v1/quantities': { body: { items: [{ code: 'discharge', name: 'Discharge', unit: 'm3/s' }] } },
  'GET /api/v1/entities/7': {
    body: {
      entity_id: 7, type: 'monitoring_station', name: 'Test place', lon: null, lat: null, geom_quality: 'exact', access_class: 'public',
      attrs: {}, xrefs: [], relations: [], series: [{ ...SERIES, series_id: 71 }], attribution: [],
    },
  },
  'GET /api/v1/series/71/data': { body: { series_id: 71, unit: 'm3/s', start: starts[0], end: starts[3], resolution: 'raw', ts: [], value: [], attribution: [] } },
};
const at = (series: object[], judged = 1) => ({ body: { entity_id: 7, starts, judged, series } });

test('the page of a place shows operators which of its series have gaps, and nobody else', async () => {
  const gap = { series_id: 71, key: 'x', waiting: [starts[3]], cells: [{ start: starts[1], due: 24, came: 0, missing: 24, whole: 1, why: { code: 'not_loaded', n: 24, of: null } }] };
  stubApi({ ...PLACE, 'GET /api/v1/auth/me': { body: person('operator') }, 'GET /api/v1/ops/missing-at/7': at([gap]) });
  await renderApp('/entities/7');
  const strip = await screen.findByRole('slider', { name: 'Discharge, missing by time' });
  act(() => strip.focus());
  await userEvent.keyboard('{Home}{ArrowRight}');
  expect(strip).toHaveAttribute('aria-valuetext', expect.stringContaining('in our files, but not in the database'));
  await userEvent.keyboard('{End}');
  expect(strip).toHaveAttribute('aria-valuetext', expect.stringContaining('not due yet'));
});

test('a place without gaps says so in one line, one that is not counted says nothing', async () => {
  stubApi({ ...PLACE, 'GET /api/v1/auth/me': { body: person('operator') }, 'GET /api/v1/ops/missing-at/7': at([]) });
  await renderApp('/entities/7');
  expect(await screen.findByText('Nothing is missing in the last 31 days.')).toBeInTheDocument();
  expect(screen.queryByRole('slider')).not.toBeInTheDocument();
});

test('who is no operator is not even asked for', async () => {
  const calls = stubApi({ ...PLACE, 'GET /api/v1/auth/me': { body: person('viewer') } });
  await renderApp('/entities/7');
  expect(await screen.findByRole('heading', { level: 1, name: 'Test place' })).toBeInTheDocument();
  expect(calls.some((c) => c.url.includes('/ops/'))).toBe(false);
});

test('the page of a source shows its own row only', async () => {
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/sources/test_gaps': { body: { name: 'test_gaps', title: 'Test gaps', domain: 'hydro', publisher: 'X', access_class: 'public', n_series: 1, n_obs: 5, n_road_sections: 0, licence: null, licence_url: null, attribution: null, landing_url: null, first_ts: null, last_ts: null } },
    'GET /api/v1/catalogue': { body: { groups: [], variables: [] } },
    'GET /api/v1/series': { body: { items: [], next: null, attribution: [] } },
    'GET /api/v1/ops/missing': {
      body: {
        span: 'month', unit: 'day', starts, counted_at: '2026-12-23T10:00:00Z', irregular: [],
        rows: [row('test_gaps', '', [cell(starts[1]!, 50, 100)]), row('test_old', '', [cell(starts[1]!, 50, 100)])],
      },
    },
  });
  await renderApp('/catalogue/sources/test_gaps');
  expect(await screen.findByRole('slider', { name: 'test gaps, missing by time' })).toBeInTheDocument();
  expect(screen.getAllByRole('slider')).toHaveLength(1);
  expect(screen.getByRole('link', { name: 'Missing data of all sources' })).toHaveAttribute('href', '/ops/missing');
});

test('the last 24 hours are told in local time, with the places of a source', async () => {
  const hours = ['2026-12-23T07:00:00Z', '2026-12-23T08:00:00Z', '2026-12-23T09:00:00Z'];
  const hour = (i: number, came: number, due: number) => ({ start: hours[i], came, due, missing: Math.max(0, due - came), series: 3, short: came < due ? 1 : 0, silent: 0 });
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ops/missing': { body: { span: 'month', unit: 'day', starts, counted_at: '2026-12-23T10:00:00Z', irregular: [], rows: [] } },
    'GET /api/v1/ops/missing-hours': {
      body: { starts: hours, rows: [
        { source: 'test_gaps', feed: '', due: 24, missing: 8, complete: false, cells: [hour(0, 12, 12), hour(1, 4, 12), hour(2, 3, 0)] },
        { source: 'test_whole', feed: '', due: 24, missing: 0, complete: true, cells: [hour(0, 12, 12)] },
      ] },
    },
    'GET /api/v1/ops/missing-hours/test_gaps': {
      body: { source: 'test_gaps', feed: '', starts: hours, waiting: [hours[2]], n_places: 1, places: [
        { place: 7, name: 'Test place', series: 1, missing: 8, cells: [{ start: hours[1], due: 8, came: 0, missing: 8 }] },
      ] },
    },
  });
  await renderApp('/ops/missing');
  await userEvent.click(await screen.findByRole('button', { name: '24 hours' }));
  const strip = await screen.findByRole('slider', { name: 'test gaps, missing by time' });
  act(() => strip.focus());
  await userEvent.keyboard('{Home}{ArrowRight}');
  expect(strip).toHaveAttribute('aria-valuetext', '23 December, 09:00 – 10:00: 4 of about 12 values came');
  expect(screen.getByText('1 source complete').closest('details')).toHaveTextContent('test whole');
  await userEvent.click(screen.getByRole('button', { name: 'test gaps' }));
  const place = await screen.findByRole('slider', { name: 'Test place, missing by time' });
  act(() => place.focus());
  await userEvent.keyboard('{End}');
  expect(place).toHaveAttribute('aria-valuetext', expect.stringContaining('not due yet'));
});

test('silent stations: since when, for how long, and why only where it is known', async () => {
  const ago = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString();
  const quiet = (n: number, more = {}) => ({ source: 'arso_live', feed: 'obs', place: n, name: `Station ${n}`, silent: 1, of: 40, since: ago(n + 1), why: null as string | null, ...more });
  const stations = [
    quiet(1, { why: 'absent' }), quiet(2, { why: 'empty' }), quiet(3),
    quiet(4, { feed: 'aq', place: null, name: null, silent: 6, of: 6 }), ...[5, 6, 7, 8, 9, 10, 11, 12].map((n) => quiet(n)),
  ];
  stubApi({
    ...BASE,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ops/silent-stations': { body: { stations } },
    'GET /api/v1/ops/missing': { body: { span: 'month', unit: 'day', starts, counted_at: null, rows: [], irregular: [] } },
  });
  await renderApp('/ops/missing');
  const part = await screen.findByRole('region', { name: 'Silent stations' });
  const line = async (name: string) => (await within(part).findByText(name)).closest('li')!;
  expect(await line('Station 1')).toHaveTextContent(/ARSO live: weather.*since .* \(2 days\).*not in the provider's files of the last day/);
  expect(within(part).getByRole('link', { name: 'Station 1' })).toHaveAttribute('href', '/entities/1');
  expect(await line('Station 2')).toHaveTextContent('in the provider\'s files, but without new values');
  expect(await line('Station 3')).not.toHaveTextContent("provider's files");
  expect(await line('All 6 stations of the source')).toHaveTextContent('ARSO live: air quality');
  const more = within(part).getByText('2 more, silent for longer').closest('details')!;
  expect(more).not.toHaveAttribute('open');
  expect(within(more).getByText('Station 12')).toBeInTheDocument();
  expect(within(more).queryByText('Station 10')).not.toBeInTheDocument();
});
