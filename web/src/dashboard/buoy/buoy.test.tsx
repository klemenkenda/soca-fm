import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { person, renderApp, stubApi } from '../../test/app';
import { beaufort, columns, flow, lastWhole, layering, meanFlow, point, rose, slotOf, sortOut, storms, usual, type Buoy, type Row } from './data';

const row = (days: [string, number, number?][]): Row =>
  ({ series_id: 1, unit: '', ts: days.map(([d]) => `${d}T00:00:00Z`), value: days.map(([, v]) => v), min: days.map(([, v]) => v), max: days.map(([, v, m]) => m ?? v) }) as Row;

test('a current has a speed and the direction it flows to', () => {
  expect(flow(3, 4).speed).toBe(5);
  expect([flow(0, 1).to, flow(1, 0).to, flow(0, -1).to, flow(-1, 0).to]).toEqual([0, 90, 180, 270]);
  expect([0, 44, 46, 359, 337].map(point)).toEqual([0, 1, 1, 0, 7]);
  expect([0, 7.5, 21].map(beaufort)).toEqual([0, 4, 9]);
});

test('two opposite currents are none, not their mean direction', () => {
  const east = { ...row([]), ts: ['2026-09-27T10:00:00Z', '2026-09-27T10:30:00Z'], value: [10, -10] } as Row;
  const north = { ...east, value: [0, 0] } as Row;
  const [hour] = columns(new Map([['current_e_2m_cms', east], ['current_n_2m_cms', north]]));
  expect(hour!.flows[0]!.speed).toBe(0);
  expect(hour!.flows[1]).toBeNull(); // no values at 3 m
  expect(meanFlow([null, null])).toBeNull();
});

test('what is usual comes from the other years, by date', () => {
  expect(slotOf('2025-03-01T00:00:00Z')).toBe(slotOf('2024-03-01T00:00:00Z'));
  const u = usual(row([['2024-07-01', 20], ['2025-07-02', 24], ['2023-07-01', 25], ['2026-07-01', 40]]), '2026')[slotOf('2026-07-01')]!;
  expect(u).toEqual({ low: 20, high: 25, middle: 24, years: 3 });
  expect(usual(row([['2026-07-01', 40]]), '2026')[slotOf('2026-07-01')]).toBeNull();
});

test('surface and bottom are compared only on days that have both', () => {
  const l = layering(row([['2026-09-26', 24], ['2026-12-18', 12]]), row([['2026-09-26', 20]]));
  expect(l.map((d) => [d.ts.slice(0, 10), d.by])).toEqual([['2026-09-26', 4]]);
});

test('a high wave without wind is a fault, and a storm counts once', () => {
  const waves = row([['2012-02-04', 2, 4.8], ['2012-02-05', 2, 4.4], ['2015-02-06', 2, 4.1], ['2022-08-03', 1, 8.6], ['2025-12-23', 1, 6.7]]);
  const winds = row([['2012-02-04', 15, 21], ['2012-02-05', 15, 20], ['2015-02-06', 15, 22], ['2022-08-03', 3, 5], ['2025-12-23', 5, 10]]);
  const found = storms(waves, winds, 8);
  expect(found.storms.map((s) => s.ts.slice(0, 10))).toEqual(['2012-02-04', '2015-02-06']);
  expect(found.doubtful.map((s) => s.wave)).toEqual([8.6, 6.7]);
});

test("a rose leaves out NIB's code for no direction", () => {
  const r = rose(row([['2026-01-01', 12], ['2026-01-02', 2], ['2026-01-03', 5]]), row([['2026-01-01', 45], ['2026-01-02', 359], ['2026-01-03', 655.35]]), [10]);
  expect(r.n).toBe(2);
  expect(r.shares[2]).toEqual([0, 0.5]);
  expect(r.shares[0]).toEqual([0.5, 0]);
});

test('parts that ended are told from those that report, and the last moment of all is found', () => {
  const reading = (ts: string) => ({ value: 1, ts, by: 'NIB' as const, broken: false });
  const { fresh, ended } = sortOut(new Map([['a', reading('2026-12-18T15:30:00Z')], ['b', reading('2026-09-27T15:30:00Z')]]), Date.parse('2026-12-22T17:00:00Z'));
  expect([...fresh.keys()]).toEqual(['a']);
  expect([...ended]).toEqual([['b', '2026-09-27T15:30:00Z']]);
  const names = ['sea_temp_3m_c', 'sea_temp_bottom_c', 'salinity_3m_psu', 'wind_speed_ms', 'wave_height_mean_m', 'current_e_2m_cms'];
  const buoy = (last: (n: string) => string) => new Map(names.map((n) => [n, { last_ts: last(n) }])) as unknown as Buoy;
  expect(lastWhole(buoy((n) => (n.startsWith('wave') ? '2026-09-27T15:30:00Z' : '2026-12-18T15:30:00Z')))).toBe('2026-09-27T15:30:00.000Z');
  expect(lastWhole(new Map() as Buoy)).toBeNull();
});

const series = (id: number, name: string, value: number, ts: string) => ({
  series_id: id, key: `nib:buoy:vida:${name}:30min`, source: 'nib_buoy', variable: name, access_class: 'restricted', last_ts: ts, latest: { ts, value },
});
const DASHBOARD = {
  slug: 'v', title: 'Vida', title_en: 'Vida', title_sl: 'Vida', access_class: 'restricted', version: 1, updated_at: '2026-12-21T06:00:00Z', may_edit: false,
  spec: { layout: [{ id: 's', x: 0, y: 0, w: 12, h: 9 }], filters: { period: '7d' }, widgets: { s: { type: 'buoy', view: 'scene' } } },
};
const table = (items: object[]) => ({
  'GET /api/v1/auth/me': { body: person('analyst') },
  'GET /api/v1/quantities': { body: { items: [] } },
  'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 1 } },
  'GET /api/v1/alerts': { body: { items: [], attribution: [] } },
  'GET /api/v1/dashboards/v': { body: DASHBOARD },
  'GET /api/v1/series': { body: { items, next: null, attribution: [] } },
  'GET /api/v1/series/latest': { body: { items, attribution: [] } },
  'GET /api/v1/series/by-key': { status: 404, body: { title: 'Not found', status: 404 } },
  'POST /api/v1/data/query': { body: { start: '', end: '', resolution: '1d', series: [], attribution: [] } },
});

const ago = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString();

test('the newest values: a part that ended is empty and says since when, and an impossible value is not a measurement', async () => {
  const old = ago(80);
  stubApi(table([series(1, 'sea_temp_3m_c', 12.7, ago(0.5)), series(2, 'air_temp_c', 62.6, ago(2)), series(3, 'wave_height_mean_m', 0.14, old)]));
  await renderApp('/dashboards/v');
  const part = async (name: string) => (await screen.findByRole('heading', { name }, { timeout: 10_000 })).closest('section')!;
  expect(within(await part('In the water')).getByText('12.7 °C')).toBeInTheDocument();
  expect(within(await part('In the water')).getByText(/12 hours ago/)).toBeInTheDocument();
  expect(screen.queryByText('62.6 °C')).not.toBeInTheDocument();
  expect(screen.getByText(/The last value cannot be right: 62.6 °C/)).toBeInTheDocument();
  expect(within(await part('On the surface')).getByText(/NIB has sent no values since/)).toBeInTheDocument();
  expect(screen.queryByText('0.14 m')).not.toBeInTheDocument();
});

test('a part whose newest value is flagged invalid says so, and is not left out without a word', async () => {
  const air = { ...series(2, 'air_temp_c', 0, ago(32)), latest: { ts: ago(32), value: null } };
  stubApi(table([series(1, 'sea_temp_3m_c', 12.7, ago(0.5)), air]));
  await renderApp('/dashboards/v');
  const part = (await screen.findByRole('heading', { name: 'In the air' }, { timeout: 10_000 })).closest('section')!;
  expect(within(part).getByText(/The newest value, of .* is marked as not usable/)).toBeInTheDocument();
});

test('while some parts are silent it starts with the last moment of all, and says so', async () => {
  const [old, new_] = [ago(80), ago(1)];
  const items = [
    series(1, 'sea_temp_3m_c', 12.7, new_), series(2, 'sea_temp_bottom_c', 22.3, old), series(3, 'salinity_3m_psu', 38, new_),
    series(4, 'wind_speed_ms', 7.5, new_), series(5, 'wave_height_mean_m', 0.14, old), series(6, 'current_e_2m_cms', 3, old),
  ];
  const then = [24.1, 22.3, 37, 2, 0.14, 3].map((v, i) => ({ series_id: i + 1, unit: '', ts: [old], value: [v] }));
  stubApi({ ...table(items), 'POST /api/v1/data/query': { body: { start: '', end: '', resolution: 'raw', series: then, attribution: [] } } });
  await renderApp('/dashboards/v');
  expect(await screen.findByText(/As it was on/, {}, { timeout: 10_000 })).toBeInTheDocument();
  expect(screen.getAllByText('24.1 °C').length).toBeGreaterThan(0);
  expect(screen.queryByText('12.7 °C')).not.toBeInTheDocument(); // not of that moment
  await userEvent.setup().click(screen.getByRole('button', { name: 'Newest' }));
  expect(screen.getAllByText('12.7 °C').length).toBeGreaterThan(0);
  expect(screen.queryByText('22.3 °C')).not.toBeInTheDocument();
  expect(screen.getAllByText(/NIB has sent no values since/).length).toBeGreaterThanOrEqual(3);
});

test('whoever may not see the source is told so', async () => {
  stubApi(table([]));
  await renderApp('/dashboards/v');
  expect(await screen.findByText(/You may not see this/, {}, { timeout: 10_000 })).toBeInTheDocument();
});
