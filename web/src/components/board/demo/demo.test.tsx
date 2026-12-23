import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { person, renderApp, stubApi } from '../../../test/app';
import { between, classOf, counted, DAY_MIN, DAY_S, labels, LIMIT_MS, minuteAt, secondAt, totalAt } from './run';

// every number here is invented
const empty = { body: { items: [], next: null, attribution: [] } };
const DAY = { code: 'flood-2023', day: '2023-08-04', interventions: 9 };
const api = (more: object = {}) => ({
  'GET /api/v1/auth/me': { body: person('operator') },
  'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 5, last_loaded: '2026-12-23T00:00:00Z' } },
  'GET /api/v1/alerts': empty,
  'GET /api/v1/forecasts/warnings': empty,
  'GET /api/v1/events': { body: { ...empty.body, features: [] } },
  'GET /api/v1/exposure': { body: { items: [], attribution: [] } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [], bands: [] } },
  'GET /api/v1/map/roads': { body: { roads: [] } },
  'GET /api/v1/demo': { body: { items: [DAY] } },
  'GET /api/v1/demo/flood-2023': {
    body: {
      ...DAY, start: '2023-08-03T22:00:00Z', end: '2023-08-04T22:00:00Z', step_min: 10, middle_day: 2,
      places: [{ municipality_id: 1, name: 'Mesto', counts: [[0, 4], [143, 5]] }],
      rain: [{ name: 'Postaja', lon: 14.5, lat: 46, mm: Array(48).fill(1) }],
      rivers: [{ entity_id: 3, name: 'Reka', lon: 14.5, lat: 46, quantity: 'discharge', unit: 'm3/s', value: 250, level: 2, threshold: 200 }],
      attribution: [],
    },
  },
  ...more,
});
const ALARM = {
  alert_id: 5, rule: 'high_water_3', class: 'hazard', level: 'alarm', state: 'open', subject: 'series:2', series_id: 2, quantity: 'discharge',
  title: 'High water', opened_at: '2026-12-23T00:00:00Z', lon: 14.5, lat: 46, last_value: 900, unit: 'm3/s',
};
const alarms = (...items: object[]) => ({ 'GET /api/v1/alerts': { body: { items, next: null, attribution: [] } } });

beforeEach(() => void vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null));
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const start = async (answers = api()) => {
  const calls = stubApi(answers);
  const app = await renderApp('/board');
  await userEvent.click(await screen.findByRole('button', { name: 'Demo' }));
  expect(await screen.findByText('DEMO · 4 August 2023 · not live')).toBeInTheDocument();
  return { ...app, calls };
};
const gone = () => waitFor(() => expect(screen.queryByText(/^DEMO/)).not.toBeInTheDocument());

test('the time runs through the whole day, slower at its peak, and back', () => {
  expect([minuteAt(0), minuteAt(DAY_S), minuteAt(DAY_S + 9)]).toEqual([0, DAY_MIN, DAY_MIN]);
  for (const m of [0, 95, 420, 700, 1439]) expect(minuteAt(secondAt(m))).toBeCloseTo(m, 6);
  expect(secondAt(480) - secondAt(420)).toBeGreaterThan(1.5 * (secondAt(1080) - secondAt(1020)));
});

test('the counter ends at what was counted, and never runs ahead of it', () => {
  const { total, of } = counted({ step_min: 10, places: [{ municipality_id: 1, name: 'A', counts: [[0, 4], [2, 1]] }, { municipality_id: null, name: null, counts: [[143, 5]] }] });
  expect([total[0], total[1], total[2], total[143]]).toEqual([4, 4, 5, 10]);
  expect(of.get(1)![143]).toBe(5);
  expect([0, 5, 10, 15, DAY_MIN - 0.01, DAY_MIN].map((m) => totalAt(total, m, 10))).toEqual([0, 2, 4, 4, 9, 10]);
  expect([0, 1, 5, 150].map(classOf)).toEqual([0, 1, 2, 5]);
});

test('numbers do not lie on each other; the largest keeps its name', () => {
  const got = labels([{ id: 1, name: 'Small', n: 30, x: 105, y: 100 }, { id: 2, name: 'Large', n: 300, x: 100, y: 100 }, { id: 3, name: 'Few', n: 2, x: 500, y: 100 }]);
  expect(got).toEqual([{ id: 2, name: 'Large', x: 100, y: 100, named: true }]);
});

test('at the end a name moves aside for a gauge, and is left out where there is no room', () => {
  const town = { name: 'Mesto', n: 9, x: 100, y: 100 };
  expect(between([town], [])).toEqual([town]);
  expect(between([town], [[100, 100, 0]])[0]!.y).not.toBe(100);
  expect(between([town], [60, 80, 100, 120, 140].map((y) => [100, y, 3]))).toEqual([]);
});

test('whoever has no day to play sees no button; nor does anybody while radiation is raised', async () => {
  stubApi(api({ 'GET /api/v1/demo': { body: { items: [] } } }));
  const first = await renderApp('/board');
  await screen.findByRole('link', { name: 'Data and licences' });
  await waitFor(() => expect(first.client.isFetching()).toBe(0));
  expect(screen.queryByRole('button', { name: 'Demo' })).not.toBeInTheDocument();
  first.unmount();
  stubApi(api(alarms({ ...ALARM, quantity: 'dose_rate', level: 'warning' })));
  const second = await renderApp('/board');
  await screen.findByText(/RADIATION/);
  await waitFor(() => expect(second.client.isFetching()).toBe(0));
  expect(screen.queryByRole('button', { name: 'Demo' })).not.toBeInTheDocument();
});

test('it says all the time that it is not live, shows the end as worked out afterwards, and only reads', async () => {
  const { calls } = await start();
  const bar = await screen.findByRole('slider', { name: 'Time of the day' });
  await userEvent.click(screen.getByRole('button', { name: 'Pause' }));
  act(() => {
    (bar as HTMLInputElement).value = String(DAY_MIN);
    bar.dispatchEvent(new Event('input', { bubbles: true }));
  });
  expect(await screen.findByText(/^Worked out afterwards from the day's means/)).toBeInTheDocument();
  expect(screen.getByText('An ordinary day of 2023: 2')).toBeInTheDocument();
  expect(screen.getByTestId('demo-total')).toHaveTextContent('9');
  expect(screen.getByText('1 gauge above a high-water level (1 to 3)')).toBeInTheDocument();
  expect(screen.getByText('DEMO · 4 August 2023 · not live')).toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', { name: 'Back to live' }));
  await gone();
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

const red = {
  id: 77, geometry: null,
  properties: { type: 'warning_flood', severity: 3, t_start: '2026-01-01T00:00:00Z', t_end: null, first_seen: '2026-01-01T00:00:00Z', lon: 14.5, lat: 46, attrs: { office: 'arso', area: 'Osrednja', area_en: 'Central' } },
};
test.each([
  ['an alarm that opens', alarms({ ...ALARM, alert_id: 4 }, { ...ALARM, title: 'New alarm' }), /^New alarm/],
  ['radiation that is raised', alarms({ ...ALARM, alert_id: 4 }, { ...ALARM, quantity: 'dose_rate', level: 'warning' }), /RADIATION/],
  ['a red warning of ARSO', { ...alarms({ ...ALARM, alert_id: 4 }), 'GET /api/v1/events': { body: { ...empty.body, features: [red] } } }, /^ARSO/],
])('%s ends it at once and stands on the live board', async (_, news, words) => {
  const { client } = await start(api(alarms({ ...ALARM, alert_id: 4 })));
  await act(() => client.refetchQueries());
  expect(screen.getByText(/^DEMO/)).toBeInTheDocument(); // the alarm that was open before does not end it
  stubApi(api(news));
  await act(() => client.refetchQueries());
  await gone();
  expect(screen.getAllByText(words).length).toBeGreaterThan(0);
});

test('a lost connection ends it, and the live board says so', async () => {
  await start();
  const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
  act(() => void window.dispatchEvent(new Event('offline')));
  await gone();
  expect(screen.getByRole('alert')).toHaveTextContent(/connection/i);
  expect(screen.queryByRole('button', { name: 'Demo' })).not.toBeInTheDocument();
  online.mockRestore();
  act(() => void window.dispatchEvent(new Event('online'))); // the store of answers remembers it across tests
});

test('a day that cannot be loaded leaves the live board', async () => {
  stubApi(api({ 'GET /api/v1/demo/flood-2023': { status: 404, body: { title: 'Not Found' } } }));
  await renderApp('/board');
  await userEvent.click(await screen.findByRole('button', { name: 'Demo' }));
  await gone();
  expect(await screen.findByRole('button', { name: 'Demo' })).toBeInTheDocument();
});

test('it goes back by itself after ten minutes, also when it was paused', async () => {
  // written by hand: the test library takes a mocked setTimeout for a stopped clock
  const real = window.setTimeout;
  const ends: (() => void)[] = [];
  window.setTimeout = ((f: () => void, ms?: number) => {
    if (ms === LIMIT_MS) ends.push(f);
    return real(f, ms);
  }) as typeof window.setTimeout;
  try {
    await start();
    await userEvent.click(await screen.findByRole('button', { name: 'Pause' }));
    expect(ends).toHaveLength(1); // Pause does not begin the ten minutes anew
    act(ends[0]!);
    await gone();
  } finally {
    window.setTimeout = real;
  }
});
