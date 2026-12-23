import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createElement } from 'react';
import { afterEach, expect, test, vi } from 'vitest';

import type { MapBase } from '../../api/queries';
import { person, renderApp, stubApi } from '../../test/app';
import type { LiveEvent } from './live';
import { loadOf } from './load';
import { LoadKey } from './LoadKey';

type Municipality = MapBase['municipalities'][number];
const NOW = Date.parse('2026-12-23T12:00:00Z');
// every number here is invented
const places = new Map(
  ([[1, 300], [2, 3000], [3, 290_000], [4, null], [5, 2000]] as const).map(([id, residents]) => [id, { entity_id: id, name: `M${id}`, geometry: {}, residents } as Municipality]),
);
const events = (id: number | null, n: number, type = 'intervention_fire', hoursAgo = 1) =>
  Array.from({ length: n }, () => ({ event: { type, entity_id: id, t_start: new Date(NOW - hoursAgo * 3_600_000).toISOString() } }) as LiveEvent);

test('by inhabitants, only from three events on, and only interventions of the last 24 hours', () => {
  const got = loadOf(
    [
      ...events(1, 2), // two among 300 people are no storm
      ...events(2, 9), ...events(2, 5, 'closure'), ...events(2, 5, 'intervention_fire', 25),
      ...events(3, 40), ...events(4, 9), ...events(5, 20), ...events(null, 9), ...events(99, 9),
    ],
    places,
    NOW,
  );
  expect([...got.values()].map((l) => [l.id, l.n, l.step])).toEqual([[1, 2, 0], [2, 9, 3], [3, 40, 0], [4, 9, 0], [5, 20, 4]]);
  expect(got.get(2)!.rate).toBe(3);
  expect(got.get(4)!.rate).toBeNull();
});

afterEach(() => vi.restoreAllMocks());

test('the board reads every page of events, colours by all of them, and tells the numbers of the municipality chosen', async () => {
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
  const none = { body: { items: [], next: null, attribution: [] } };
  const square = { type: 'Polygon', coordinates: [[[14, 46], [14.5, 46], [14.5, 46.3], [14, 46.3], [14, 46]]] };
  const calls = stubApi({
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 5, last_loaded: new Date().toISOString() } },
    'GET /api/v1/alerts': none,
    'GET /api/v1/forecasts/warnings': none,
    'GET /api/v1/demo/days': { body: { items: [] } },
    'GET /api/v1/exposure': { body: { items: [], attribution: [] } },
    'GET /api/v1/map/base': { body: { country: null, rivers: [], bands: [], municipalities: [{ entity_id: 7, name: 'Mesto', geometry: square, residents: 4000 }] } },
    'GET /api/v1/map/roads': { body: { roads: [] } },
  });
  const rest = globalThis.fetch;
  const at = new Date(Date.now() - 600_000).toISOString();
  const page = (from: number) =>
    Array.from({ length: 2 }, (_, i) => ({ event_id: from + i, type: 'intervention_natural', source: 'sos112', ext_id: '', t_start: at, t_end: null, entity_id: 7, geom_quality: 'unknown', attrs: {}, first_seen: at, last_seen: at }));
  vi.stubGlobal('fetch', async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname !== '/api/v1/events') return rest(request);
    const json = (body: object) => new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } });
    if (url.searchParams.get('format') === 'geojson') return json({ type: 'FeatureCollection', features: [], attribution: [] });
    return json(url.searchParams.get('cursor') === 'more' ? { items: page(3), next: null, attribution: [] } : { items: page(1), next: 'more', attribution: [] });
  });
  await renderApp('/board');
  expect(await screen.findByText('Mesto: 4 interventions, 1 per 1,000 inhabitants')).toBeInTheDocument(); // for those who cannot see the colour
  const area = document.querySelector('path[data-load="2"]')!;
  await userEvent.click(area);
  expect(screen.getByRole('status')).toHaveTextContent('Mesto: 4 interventions, 1 per 1,000 inhabitants');
  expect(calls.every((c) => c.method === 'GET')).toBe(true);
});

test('who may not see interventions is not told that there were none', async () => {
  const quiet = { id: 7, name: 'Mesto', n: 0, rate: null, step: 0 };
  const { container, rerender } = render(createElement(LoadKey, { loads: new Map(), chosen: quiet }));
  expect(container).toBeEmptyDOMElement();
  // among the interventions of others, none is a true answer
  rerender(createElement(LoadKey, { loads: new Map([[8, { id: 8, name: 'Kraj', n: 1, rate: 0.1, step: 0 }]]), chosen: quiet }));
  expect(screen.getByRole('status')).toHaveTextContent('Mesto: 0 interventions');
});
