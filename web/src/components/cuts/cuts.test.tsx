import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, test } from 'vitest';

import { person, renderApp, stubApi } from '../../test/app';
import { cutsOf, grouped, type CutState } from './cuts';

const HOUR = 3_600_000;
const NOW = Date.now();
const at = (h: number) => new Date(NOW + h * HOUR).toISOString();
let id = 100;
const cut = (kind: 'planned' | 'unplanned', from: number, to: number | null, more: object = {}) => ({
  event_id: ++id, type: `power_cut_${kind}`, source: 'power_cuts', ext_id: `${id}`, t_start: at(from), t_end: to === null ? null : at(to), lon: 14.5, lat: 46.05,
  geom_quality: 'exact', entity_id: 1, severity: null, magnitude: null, first_seen: at(-20), last_seen: at(0),
  attrs: { distributor: 'Elektro Maribor', station: `TP ${id}` }, ...more,
}); // prettier-ignore
const none = { items: [], next: null, attribution: [] };

test('what is on now, what is announced, and what is over', () => {
  const items = [
    cut('planned', -1, 2),
    cut('unplanned', -1, null),
    cut('unplanned', 3, 5), // ahead, so only announced
    cut('planned', -5, -1),
    cut('planned', -5, -1, { attrs: { open: true } }), // later than planned, still listed
    cut('planned', -1, 2, { lon: null, lat: null, geom_quality: 'unknown' }),
    cut('planned', -1, 2, { lon: null, lat: null, entity_id: null }),
  ];
  const got = cutsOf(items as never, NOW, new Map([[1, [14, 46]]]));
  expect(got.map((c) => [c.state, c.near])).toEqual([
    ['planned', false], ['unplanned', false], ['announced', false], ['planned', false], ['planned', true],
  ]); // prettier-ignore
});

test('near ones are one mark: the most important shows, and only its like are counted', () => {
  const p = (x: number, state: CutState, near = false) => ({ x, y: 0, state, near });
  const got = grouped([p(0, 'announced'), p(5, 'planned', true), p(8, 'planned', true), p(300, 'announced')], 26);
  expect(got.map((g) => [g.x, g.state, g.n, g.list.length, g.near])).toEqual([[5, 'planned', 2, 3, true], [300, 'announced', 1, 1, false]]);
});

const answers = (granted: boolean, now: object[] = [], coming: object[] = [], more: string[] = []) => ({
  'GET /api/v1/auth/me': { body: person('viewer') },
  'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 5, last_loaded: at(0) } },
  'GET /api/v1/events/types': { body: { items: [] } },
  'GET /api/v1/sources': { body: { items: granted ? ['power_cuts', ...more].map((name) => ({ name, publisher: `Publisher of ${name}` })) : [{ name: 'lightning' }] } },
  'GET /api/v1/alerts': { body: none },
  'GET /api/v1/forecasts/warnings': { body: none },
  'GET /api/v1/events': { body: { ...none, features: [] } },
  'GET /api/v1/events?phase=now': { body: { ...none, items: now } },
  'GET /api/v1/events?phase=coming': { body: { ...none, items: coming } },
  'GET /api/v1/exposure': { body: { items: [], attribution: [] } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [], bands: [] } },
  'GET /api/v1/map/roads': { body: { roads: [] } },
  'GET /api/v1/demo/days': { body: { items: [] } },
});

test('who may not see the cuts is not told that there are any, and nothing is asked for', async () => {
  const calls = stubApi(answers(false, [cut('planned', -1, 2)]));
  for (const path of ['/situation', '/board']) {
    const app = await renderApp(path);
    await waitFor(() => expect(calls.some((c) => c.url.includes('/sources'))).toBe(true));
    await waitFor(() => expect(app.client.isFetching()).toBe(0));
    expect(document.body.textContent).not.toMatch(/power cut|Elektro/i);
    expect(calls.some((c) => c.url.includes('power_cut'))).toBe(false);
    app.unmount();
  }
});

test('the situation page lists the cuts of now and says all of the one chosen', async () => {
  const one = cut('planned', -1, 3, { geom_quality: 'settlement', attrs: { distributor: 'Elektro Gorenjska', station: 'LIPA', area: 'Kranj', reason: 'Revizija' } });
  stubApi(answers(true, [one], [cut('planned', 5, 6)]));
  await renderApp('/situation');
  const row = await screen.findByRole('button', { name: /Kranj, TP LIPA|Kranj, TP Lipa/ });
  await userEvent.click(row);
  const card = (await screen.findByText(/known only by its settlement/)).closest('li')!;
  expect(card).toHaveTextContent('Elektro Gorenjska');
  expect(card).toHaveTextContent('revizija');
});

test('the board: a failure by name, a planned cut without one, the count, and what is missing', async () => {
  const items = [cut('unplanned', -0.2, null, { event_id: 71 }), cut('planned', -1, 3, { event_id: 72, lon: 15.6, lat: 46.5 }), cut('planned', -1, 3, { event_id: 73, lon: null, lat: null, entity_id: null })];
  stubApi(answers(true, items));
  await renderApp('/board');
  const failure = (await screen.findByText('power failure')).closest('li')!;
  expect(failure).toHaveAttribute('data-new');
  expect(failure.querySelector('a')).toHaveAttribute('href', '/situation?event=71');
  const planned = screen.getByText('planned power cut').closest('li')!;
  expect(planned).toHaveAttribute('data-rank', 'calm');
  expect(planned).not.toHaveAttribute('data-new');
  expect(screen.getByText('Power cuts: 3 now, 0 more today')).toBeInTheDocument();
  expect(screen.getByText('without Elektro Ljubljana and Elektro Celje')).toBeInTheDocument();
});

// invented: an area, no station, and a place known by its settlement or not at all
const celje = (event_id: number, more: object = {}) =>
  cut('planned', -1, 3, { event_id, source: 'celje_cuts', geom_quality: 'settlement', attrs: { distributor: 'Elektro Celje', unit: 'Vzorec', area: 'Vzorčna vas z okolico', reason: null }, ...more });

test('an admin reads that Elektro Celje is for admins only, and its cuts stand in the list also without a place', async () => {
  stubApi(answers(true, [cut('planned', -1, 2), celje(91), celje(92, { lon: null, lat: null, geom_quality: 'unknown', entity_id: null, attrs: { distributor: 'Elektro Celje', area: 'Drugi vzorec' } })], [], ['celje_cuts']));
  const app = await renderApp('/situation');
  await userEvent.click(await screen.findByRole('button', { name: /Drugi vzorec/ }));
  expect(await screen.findByText('Publisher of celje_cuts', { exact: false })).toBeInTheDocument(); // not of the other distributors
  expect(screen.queryByText('Publisher of power_cuts', { exact: false })).not.toBeInTheDocument();
  expect(screen.getByText(/Elektro Celje are shown to admins only, and only the planned ones; permission is asked for/)).toBeInTheDocument();
  app.unmount();
  await renderApp('/board');
  expect(await screen.findByText('Elektro Celje for admins only; without Elektro Ljubljana')).toBeInTheDocument();
});

test('everybody else reads the sentence of before, and no word that somebody sees more', async () => {
  for (const path of ['/situation', '/board']) {
    stubApi(answers(true, [cut('planned', -1, 2)]));
    const app = await renderApp(path);
    expect(await screen.findByText(/without Elektro Ljubljana and Elektro Celje|Elektro Ljubljana and Elektro Celje are missing/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/admins? only|permission is asked/i);
    app.unmount();
  }
});

test('the board: fog told for both directions is one calm mark, and only for who may see it', async () => {
  const fog = (event_id: number) => ({ ...cut('planned', -1, null), event_id, type: 'weather_condition', source: 'nap', attrs: { road: 'A1, Vzorec', text_en: 'fog', open: true } });
  const table = { ...answers(false), 'GET /api/v1/events?phase=now': { body: (r: Request) => ({ ...none, items: r.url.includes('weather_condition') ? [fog(81), fog(82)] : [] }) } };
  const without = stubApi(table);
  const app = await renderApp('/board');
  await waitFor(() => expect(without.some((c) => c.url.includes('/sources'))).toBe(true));
  await waitFor(() => expect(app.client.isFetching()).toBe(0));
  expect(without.some((c) => c.url.includes('weather_condition'))).toBe(false);
  app.unmount();
  stubApi({ ...table, 'GET /api/v1/sources': { body: { items: [{ name: 'nap' }] } } });
  await renderApp('/board');
  await waitFor(() => expect(document.querySelectorAll('li[data-rank=calm] a[href="/situation?event=81,82"] [data-road=fog]')).toHaveLength(1));
  expect(document.body.textContent).not.toMatch(/Power cuts/);
});
