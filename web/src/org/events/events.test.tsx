// Finding events of a municipality: nothing twice, nothing private, the search in the address. All events are made up.
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import type { EventItem } from '../../api/queries';
import { person, renderApp, stubApi } from '../../test/app';
import { askedFor, byMonth, once, startOf, USUAL } from './data';

const event = (event_id: number, type: string, t_start: string, more: Partial<EventItem> = {}): EventItem => ({
  event_id, type, source: 'x', ext_id: `x${event_id}`, t_start, t_end: null, first_seen: t_start, last_seen: t_start, geom_quality: 'unknown', lon: null, lat: null, entity_id: 1, severity: null, magnitude: null, attrs: {}, ...more,
}); // prettier-ignore
const type = (code: string, parent: string | null = null) => ({ code, parent, name: `Name of ${code}`, severity_scale: null });
const TYPES = [type('intervention'), type('intervention_fire', 'intervention'), type('intervention_medical', 'intervention'), type('traffic_accident'), type('reported_accident', 'road_event'), type('road_event'), type('lightning')];
const KNOWN = new Map(TYPES.map((x) => [x.code, x]));

test('help to an ill person is never asked for, whatever is chosen', () => {
  expect(askedFor(['intervention'], KNOWN)).toEqual(['intervention_fire']);
  expect(askedFor(['intervention_medical', 'traffic_accident'], KNOWN)).toEqual(['traffic_accident']);
  for (const chosen of [[], ['intervention_medical'], ['no_such_type']]) {
    const types = askedFor(chosen, KNOWN);
    expect(types).toContain('intervention_fire');
    expect(types).not.toContain('intervention');
    expect(types).not.toContain('intervention_medical');
  }
  expect(USUAL).not.toContain('lightning');
});

test('a day begins at midnight in Slovenia, in winter, in summer and when the clocks change', () => {
  expect(startOf('2026-01-15')).toBe('2026-01-14T23:00:00.000Z');
  expect(startOf('2026-07-15')).toBe('2026-07-14T22:00:00.000Z');
  expect(startOf('2026-03-29')).toBe('2026-03-28T23:00:00.000Z');
  expect(startOf('2026-03-29', 1)).toBe('2026-03-29T22:00:00.000Z');
  expect(startOf('2026-10-25', 1)).toBe('2026-10-25T23:00:00.000Z');
});

test('an intervention stands once: from the report before its last day, from the live list from it on', () => {
  const live = { attrs: { live: true } };
  const all = [
    event(1, 'intervention_fire', '2026-12-20T10:00:00Z', live),
    event(2, 'intervention_fire', '2026-12-10T10:20:00Z', live),
    event(3, 'intervention_fire', '2026-12-10T10:00:00Z'),
    event(4, 'intervention_medical', '2026-12-09T10:00:00Z'),
    event(5, 'traffic_accident', '2026-12-08T10:00:00Z'),
  ];
  expect(once(all, '2026-12-15').map((e) => e.event_id)).toEqual([1, 3, 5]);
  expect(once(all, '2026-12-10').map((e) => e.event_id)).toEqual([1, 2, 5]);
  expect(once(all.slice(0, 2), undefined)).toHaveLength(2);
});

test('the months are those of Slovenia', () => {
  const months = byMonth([event(1, 'lightning', '2026-07-31T22:30:00Z'), event(2, 'lightning', '2026-07-31T21:30:00Z')]);
  expect(months.map((m) => m.month)).toEqual(['2026-08', '2026-07']);
});

const box = { type: 'Polygon', coordinates: [[[14, 46], [14.2, 46], [14.2, 46.2], [14, 46.2], [14, 46]]] };
const LIST = [event(11, 'intervention_fire', '2026-05-03T10:00:00Z'), event(12, 'traffic_accident', '2026-04-02T08:00:00Z', { severity: 2 }), event(13, 'intervention_medical', '2026-04-01T08:00:00Z')];
const TABLE = {
  'GET /api/v1/auth/me': { body: person('viewer', { orgs: [{ slug: 'example', title: 'Example' }] }) },
  'GET /api/v1/news': { body: { unread: 0, items: [] } },
  'GET /api/v1/org/example': { body: { slug: 'example', title: 'Example', municipality: { entity_id: 1, name: 'Example' }, neighbours: [], bbox: [14, 46, 14.2, 46.2], bbox_around: [14, 46, 14.2, 46.2], border: box, dashboards: [], boards: [], modules: [], emblem: null } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [{ entity_id: 1, name: 'Example', geometry: box }], rivers: [] } },
  'GET /api/v1/events/types': { body: { items: TYPES } },
  'GET /api/v1/events': { body: { items: LIST, next: null, attribution: [] } },
  'GET /api/v1/org/example/boards/safety': { body: { interventions: null } },
  'GET /api/v1/events/12': { body: { ...LIST[1], geometry: null, attribution: [] } },
  'GET /api/v1/events/13': { body: { ...LIST[2], geometry: null, attribution: [] } },
}; // prettier-ignore

test('the search asks for the kind and the days in the address, and a line leads to its event', async () => {
  const calls = stubApi(TABLE);
  await renderApp('/org/example/events?type=traffic_accident&from=2026-04-01&to=2026-04-30');
  const april = await screen.findByRole('region', { name: 'April 2026' });
  const asked = () => calls.map((c) => new URL(c.url)).filter((u) => u.pathname === '/api/v1/events').map((u) => u.searchParams);
  expect(asked().map((q) => [q.getAll('type'), q.get('start'), q.get('end'), q.getAll('municipality')])).toEqual([[['traffic_accident'], '2026-03-31T22:00:00.000Z', '2026-04-30T22:00:00.000Z', ['1']]]);
  expect(within(april).getAllByRole('link').map((l) => l.getAttribute('href'))).toEqual(['/org/example/events/12']);

  await userEvent.click(screen.getByRole('button', { name: 'Interventions' }));
  await waitFor(() => expect(asked().some((q) => q.getAll('type').includes('intervention_fire'))).toBe(true));
  expect(asked().some((q) => q.getAll('type').some((x) => x === 'intervention' || x === 'intervention_medical'))).toBe(false);
}); // prettier-ignore

test('the page of one event says what is known of its place', async () => {
  stubApi(TABLE);
  await renderApp('/org/example/events/12');
  expect(await screen.findByRole('heading', { level: 1, name: 'Name of traffic_accident' })).toBeVisible();
  expect(screen.getByText('no single point is known')).toBeVisible();
  expect(screen.getByRole('link', { name: 'What else happened on that day' })).toHaveAttribute('href', '/org/example/events?from=2026-04-02&to=2026-04-02');
});

test('help to an ill person has no page', async () => {
  stubApi(TABLE);
  await renderApp('/org/example/events/13');
  expect(await screen.findByRole('heading', { level: 1, name: 'There is no such event.' })).toBeVisible();
});
