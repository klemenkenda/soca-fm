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

const answers = (granted: boolean, now: object[] = [], coming: object[] = []) => ({
  'GET /api/v1/auth/me': { body: person('viewer') },
  'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 5, last_loaded: at(0) } },
  'GET /api/v1/events/types': { body: { items: [] } },
  'GET /api/v1/sources': { body: { items: granted ? [{ name: 'power_cuts' }] : [{ name: 'lightning' }] } },
  'GET /api/v1/alerts': { body: none },
  'GET /api/v1/forecasts/warnings': { body: none },
  'GET /api/v1/events': { body: { ...none, features: [] } },
  'GET /api/v1/events?phase=now': { body: { ...none, items: now } },
  'GET /api/v1/events?phase=coming': { body: { ...none, items: coming } },
  'GET /api/v1/exposure': { body: { items: [], attribution: [] } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [], bands: [] } },
  'GET /api/v1/map/roads': { body: { roads: [] } },
  'GET /api/v1/demo': { body: { items: [] } },
});

test('who may not see the cuts is not told that there are any, and nothing is asked for', async () => {
  const calls = stubApi(answers(false, [cut('planned', -1, 2)]));
  for (const path of ['/situation']) {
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
