// The running bands: what they say and in which order, and that they keep their place when something new comes.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';

import i18n from '../../../i18n';
import { person, stubApi } from '../../../test/app';
import type { Official } from '../official';
import { Bands } from './Bands';
import { both, grouped, nowFirst, samePlace, soonFirst, warnings, type BandItem } from './order';
import { Ticker } from './Ticker';

const item = (key: string, level: BandItem['level'], at: number): BandItem => ({ key, level, at });
const keys = (list: BandItem[]) => list.map((x) => x.key).join('');

test('the most serious first, then the newest of now and the soonest of what lies ahead', () => {
  const list = [item('a', 1, 5), item('b', 3, 1), item('c', 1, 9), item('d', 2, 2)];
  expect(keys([...list].sort(nowFirst))).toBe('bdca');
  expect(keys([...list].sort(soonFirst))).toBe('bdac');
  expect(keys(both([item('a', 2, 1), item('b', 1, 1)], [item('c', 3, 9), item('d', 2, 9)]))).toBe('cadb');
});

test('many of a kind are one item, and a warning for several regions is one', () => {
  expect(grouped(['fire 1', 'crash 1', 'fire 2', 'fire 3', 'crash 2'], (x) => x.split(' ')[0]!)).toEqual([['fire 1', 'fire 2', 'fire 3'], ['crash 1'], ['crash 2']]);
  const o = (id: number, more: Partial<Official>) => ({ id, hazard: 'wind', severity: 2, announced: false, start: '2027-01-02T06:00:00Z', end: '2027-01-02T12:00:00Z', ...more }) as Official;
  const all = warnings([o(1, {}), o(2, { start: '2027-01-02T03:00:00Z', end: '2027-01-02T18:00:00Z' }), o(3, { announced: true }), o(4, { severity: 3, end: null })]);
  expect(all.map((w) => [w.all.map((x) => x.id), w.start.slice(11, 13), w.end?.slice(11, 13) ?? null])).toEqual([[[1, 2], '03', '18'], [[3], '06', '12'], [[4], '06', null]]);
});

test('a band goes on where it was: at the same item, or at the next one that is left', () => {
  const before = new Map([['a', 0], ['b', 100], ['c', 300]]);
  expect(samePlace(140, before, new Map([['new', 0], ['a', 80], ['b', 180], ['c', 380]]))).toBe(220);
  expect(samePlace(140, before, new Map([['a', 0], ['c', 100]]))).toBe(100);
  expect(samePlace(140, before, new Map([['x', 0]]))).toBe(0);
  expect(samePlace(0, new Map(), new Map([['x', 0]]))).toBe(0);
});

test('an empty band says so in a line; one that has room for all stands still and shows each once', () => {
  const { rerender } = render(<Ticker label="Now" items={[]} none="Nothing now." />);
  expect(within(screen.getByRole('region', { name: 'Now' })).getByText('Nothing now.')).toBeVisible();
  rerender(<Ticker label="Now" items={[{ key: 'a', show: () => <a href="/x">Mill</a> }]} none="Nothing now." />);
  expect(screen.getAllByText('Mill')).toHaveLength(1);
});

const HOUR = 3_600_000;
const iso = (hours: number) => new Date(Date.now() + hours * HOUR).toISOString();
const alert = (alert_id: number, place: string, more: object = {}) => ({
  alert_id, class: 'hazard', level: 'warning', state: 'open', rule: 'high_water_1', subject: `series:${alert_id}`, title: `${place}: high`, opened_at: iso(-3), last_value: 131, threshold: 128, unit: 'm3/s', place, lon: 14.5, lat: 46.1,
  label: 'first high-water level', quantity: 'discharge', evidence: {}, closed_at: null, ...more,
}); // prettier-ignore
const event = (event_id: number, type: string, place: string, more: object = {}) => ({
  event_id, type, source: 'x', t_start: iso(-1), t_end: null, first_seen: iso(-1), lon: 14.5, lat: 46.1, entity_id: null, magnitude: null, severity: null, geom_quality: 'exact', attrs: { municipality: place }, ...more,
}); // prettier-ignore

test('now and ahead: official and our own told apart in words, nothing that the board leaves out', async () => {
  await i18n.changeLanguage('en');
  const list = (items: object[]) => ({ body: { items, next: null, attribution: [] } });
  const region = (id: number, type: string, severity: number, from: number, to: number, area: string) => ({ type: 'Feature', id, geometry: null, properties: { event_id: id, type, severity, t_start: iso(from), t_end: iso(to), first_seen: iso(-5), lon: 14.5, lat: 46.1, attrs: { area } } });
  stubApi({
    'GET /api/v1/auth/me': { body: person('reader') },
    'GET /api/v1/sources': { body: { items: [], total: {} } },
    'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [] } },
    'GET /api/v1/events/types': { body: { items: [{ code: 'intervention_fire', parent: null, name: 'Fire' }] } },
    'GET /api/v1/alerts': list([alert(1, 'Mill'), alert(2, 'Bridge', { level: 'alarm', label: 'third high-water level' }), alert(4, 'Pass', { rule: 'gust_area_warning', quantity: 'wind_speed', unit: 'm/s', last_value: 3, peak_value: 27.5, threshold: 20, label: null, opened_at: iso(-9) })]),
    'GET /api/v1/forecasts/warnings': list([alert(3, 'Weir', { expected: { from: iso(20), peak: 200, peak_ts: iso(22), probability: 0.624, issued: iso(-1), model: 'm', group: 'rivers' } })]),
    'GET /api/v1/events': {
      body: (request: Request) => {
        const asked = new URL(request.url).searchParams;
        if (asked.get('format') === 'geojson') return { type: 'FeatureCollection', attribution: [], features: [region(10, 'warning_wind', 2, -2, 6, 'north'), region(11, 'warning_wind', 2, -2, 8, 'south'), region(12, 'warning_snow', 1, 10, 20, 'north')] };
        if (asked.has('phase') || !asked.getAll('type').includes('intervention_fire')) return { items: [], next: null, attribution: [] };
        return { items: [event(20, 'intervention_fire', 'Farm'), event(21, 'intervention_medical', 'Secret'), event(22, 'intervention_fire', 'Long ago', { t_start: iso(-8) }), event(23, 'closure', 'Reopened', { attrs: { road: 'Reopened', open: false } })], next: null, attribution: [] };
      },
    },
  }); // prettier-ignore
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <Bands />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const now = await screen.findByRole('region', { name: 'Now' });
  expect(await within(now).findByText('Farm')).toBeVisible();
  expect(within(now).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['/situation?alert=2', '/situation?warning=10,11', '/situation?alert=1', '/situation?alert=4', '/situation?event=20']);
  expect(now).toHaveTextContent(/measured\s*Bridge.*official\s*ARSO: wind.*North, South.*measured\s*Mill/);
  expect(now).toHaveTextContent(/Pass.*99 km\/h/);
  expect(now).not.toHaveTextContent(/Secret|Long ago|Reopened/);
  const ahead = screen.getByRole('region', { name: 'Ahead' });
  expect(within(ahead).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['/situation?alert=3', '/situation?warning=12']);
  expect(ahead).toHaveTextContent(/our forecast\s*Weir\s*over 128 m³\/s \(first high-water level\), probability 62%/);
  expect(ahead).toHaveTextContent(/official\s*ARSO: snow/);
});

test('a group says what happens, and a place with an alarm is not told again with its warning', async () => {
  await i18n.changeLanguage('sl');
  const list = (items: object[]) => ({ body: { items, next: null, attribution: [] } });
  const gust = (id: number, place: string, level: string, peak_value: number, more: object = {}) => alert(id, place, { subject: `series:${place}`, rule: `gust_area_${level}`, level, quantity: 'wind_speed', unit: 'm/s', peak_value, threshold: 20, label: 'lastna meja projekta', ...more });
  const ahead = (id: number, place: string) => alert(id, place, { subject: `series:${place}`, label: 'prva visokovodna vrednost', expected: { from: iso(5), peak: 200, peak_ts: iso(6), probability: 0.7, issued: iso(-1), model: 'm', group: 'rivers' } });
  stubApi({
    'GET /api/v1/auth/me': { body: person('reader') },
    'GET /api/v1/sources': { body: { items: [], total: {} } },
    'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [] } },
    'GET /api/v1/events/types': { body: { items: [] } },
    'GET /api/v1/alerts': list([gust(1, 'Vrh', 'alarm', 30, { threshold: 25 }), gust(2, 'Vrh', 'warning', 30), gust(3, 'Dol', 'warning', 21), gust(4, 'Log', 'warning', 22, { rule: 'gust_own_warning', label: 'meja kraja' }), gust(5, 'Gaj', 'warning', 23)]),
    'GET /api/v1/forecasts/warnings': list([ahead(6, 'Mlin'), ahead(7, 'Most'), ahead(8, 'Jez')]),
    'GET /api/v1/events': { body: (request: Request) => (new URL(request.url).searchParams.get('format') === 'geojson' ? { type: 'FeatureCollection', attribution: [], features: [] } : { items: [], next: null, attribution: [] }) },
  }); // prettier-ignore
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <Bands />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const now = await screen.findByRole('region', { name: 'Zdaj' });
  expect(await within(now).findByText('Močni sunki vetra (3)')).toBeVisible();
  expect(now).toHaveTextContent(/Gaj 83 km\/h/);
  expect(now).toHaveTextContent(/Vrh\s*sunki do 108 km\/h\s*od /); // not whose limit that is
  expect(now).not.toHaveTextContent(/meja|mejo/);
  expect(within(now).getAllByText(/Vrh/)).toHaveLength(1);
  expect(within(now).getAllByRole('link')).toHaveLength(2);
  expect(await screen.findByText('Nad prvo visokovodno vrednostjo (3)')).toBeVisible();
});
