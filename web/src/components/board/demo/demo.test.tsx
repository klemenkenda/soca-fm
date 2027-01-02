import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { person, renderApp, stubApi } from '../../../test/app';
import { DAY_MIN, DAY_S, eventsOf, expectedOf, lastDay, LIMIT_MS, minuteAt, secondAt, type DemoDay } from './run';

// every number here is invented
const empty = { body: { items: [], next: null, attribution: [] } };
const DAY: DemoDay = {
  day: '2023-08-04', start: '2023-08-03T22:00:00Z', end: '2023-08-04T22:00:00Z', types: ['intervention_natural', 'intervention_fire'],
  events: { type: [0, 0, 1], minute: [-60, 300, 420], entity_id: [1, 1, null], lon: [14.5, 14.5, 15.2], lat: [46, 46, 46.2], magnitude: [null, null, null] },
  gauges: [{ entity_id: 3, place: 'Reka', lon: 14.5, lat: 46.3, quantity: 'discharge', unit: 'm3/s', value: 250, passed: 3, level: 'alarm', threshold: 200 }],
  expected: [{ entity_id: 4, place: 'Potok', lon: 15, lat: 45.8, quantity: 'discharge', unit: 'm3/s', minute: 600, issued: '2023-08-04', expected_day: '2023-08-05', probability: 0.6, median: 50, threshold: 40 }],
  attribution: [],
};
const api = (more: object = {}) => ({
  'GET /api/v1/auth/me': { body: person('operator') },
  'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 5, last_loaded: '2026-12-23T00:00:00Z' } },
  'GET /api/v1/sources': { body: { items: [] } },
  'GET /api/v1/alerts': empty,
  'GET /api/v1/forecasts/warnings': empty,
  'GET /api/v1/events': { body: { ...empty.body, features: [] } },
  'GET /api/v1/exposure': { body: { items: [], attribution: [] } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [], bands: [] } },
  'GET /api/v1/map/roads': { body: { roads: [] } },
  'GET /api/v1/demo/days': { body: { items: ['2023-08-04'] } },
  'GET /api/v1/demo/days/2023-08-04': { body: DAY },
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

test('a power cut that begins meanwhile neither shows on the day of the past nor ends it', async () => {
  const answers: Record<string, object> = api({ 'GET /api/v1/sources': { body: { items: [{ name: 'power_cuts' }] } } });
  const { client, calls } = await start(answers as ReturnType<typeof api>);
  const cut = {
    event_id: 9, type: 'power_cut_unplanned', source: 'power_cuts', ext_id: '9', t_start: new Date(Date.now() - 60_000).toISOString(), t_end: null,
    lon: 14.5, lat: 46, geom_quality: 'exact', attrs: {}, first_seen: new Date().toISOString(), last_seen: new Date().toISOString(),
  };
  answers['GET /api/v1/events?phase=now'] = { body: { ...empty.body, items: [cut] } };
  const before = calls.length;
  await act(() => client.invalidateQueries());
  await waitFor(() => expect(calls.slice(before).some((c) => c.url.includes('phase=now'))).toBe(true));
  await waitFor(() => expect(client.isFetching()).toBe(0));
  expect(screen.getByText('DEMO · 4 August 2023 · not live')).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/power failure|Power cuts/);
});

test('the time runs through the whole day, slower at its peak, and back', () => {
  expect([minuteAt(0), minuteAt(DAY_S), minuteAt(DAY_S + 9)]).toEqual([0, DAY_MIN, DAY_MIN]);
  for (const m of [0, 95, 420, 700, 1439]) expect(minuteAt(secondAt(m))).toBeCloseTo(m, 6);
  expect(secondAt(480) - secondAt(420)).toBeGreaterThan(1.5 * (secondAt(1080) - secondAt(1020)));
});

test('the board gets the events of the 24 hours before, the newest first, and a forecast only once it could be known', () => {
  const at = (minute: number) => lastDay(eventsOf(DAY), Date.parse(DAY.start) + minute * 60_000).map((e) => e.type);
  expect([at(0), at(419), at(420)].map((e) => e.length)).toEqual([1, 2, 3]);
  expect(at(420)[0]).toBe('intervention_fire');
  expect([0, 599, 600].map((m) => expectedOf(DAY, m).length)).toEqual([0, 0, 1]);
});

test('whoever has no day to play sees no button; nor does anybody while radiation is raised', async () => {
  stubApi(api({ 'GET /api/v1/demo/days': { body: { items: [] } } }));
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

test('it is the board itself with the data of that day, says so all the time, and only reads', async () => {
  const { calls } = await start(api(alarms({ ...ALARM, place: 'Zdaj' })));
  const bar = await screen.findByRole('slider', { name: 'Time of the day' });
  await userEvent.click(screen.getByRole('button', { name: 'Pause' }));
  const to = (minute: number) =>
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(bar, String(minute));
      bar.dispatchEvent(new Event('input', { bubbles: true }));
    });
  to(420);
  expect(screen.getByText('07:00')).toBeInTheDocument();
  expect(screen.getByText(/^Friday,? 4 August/)).toBeInTheDocument();
  // an alarm on its gauge from the start, by the mean of the day
  expect(screen.getByText('Reka')).toBeInTheDocument();
  expect(screen.getByText('250 m³/s')).toBeInTheDocument();
  expect(screen.getByText('mean of the day')).toBeInTheDocument();
  expect(screen.queryByText('Zdaj')).not.toBeInTheDocument(); // nothing of the present among it
  expect(document.querySelector('[data-bands]')).toBeNull(); // the bands tell of the present only
  expect(screen.queryByText('Potok')).not.toBeInTheDocument();
  to(600);
  expect(screen.getByText('our model: on Sat')).toBeInTheDocument();
  expect(screen.getByText('above 40 m³/s (60 %)')).toBeInTheDocument();
  expect(screen.getByText('DEMO · 4 August 2023 · not live')).toBeInTheDocument();
  expect(screen.queryByRole('link', { name: /Reka/ })).not.toBeInTheDocument(); // no mark leads to the data of the present
  await userEvent.click(screen.getByRole('button', { name: 'Back to live' }));
  await gone();
  expect((await screen.findAllByText('Zdaj')).length).toBeGreaterThan(0); // on the map and in the band
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

const red = {
  id: 77, geometry: null,
  properties: { type: 'warning_flood', severity: 3, t_start: '2026-01-01T00:00:00Z', t_end: null, first_seen: '2026-01-01T00:00:00Z', lon: 14.5, lat: 46, attrs: { office: 'arso', area: 'Osrednja', area_en: 'Central' } },
};
test.each([
  ['an alarm that opens', alarms({ ...ALARM, alert_id: 4, subject: 'series:4' }, { ...ALARM, title: 'New alarm' }), /^New alarm/],
  ['radiation that is raised', alarms({ ...ALARM, alert_id: 4, subject: 'series:4' }, { ...ALARM, quantity: 'dose_rate', level: 'warning' }), /RADIATION/],
  ['a red warning of ARSO', { ...alarms({ ...ALARM, alert_id: 4, subject: 'series:4' }), 'GET /api/v1/events': { body: { ...empty.body, features: [red] } } }, /^ARSO/],
])('%s ends it at once and stands on the live board', async (_, news, words) => {
  const { client } = await start(api(alarms({ ...ALARM, alert_id: 4, subject: 'series:4' })));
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
  stubApi(api({ 'GET /api/v1/demo/days/2023-08-04': { status: 404, body: { title: 'Not Found' } } }));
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
