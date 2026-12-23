// Missing data are told by station and by source, not by measurement (D-198).
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { incidents } from './pages/AlertsPage';
import { person, renderApp, stubApi } from './test/app';

const NOTHING = { items: [], next: null, attribution: [] };
let id = 0;
const alert = (place: number, quantity: string, more = {}) => ({
  alert_id: ++id, class: 'data', level: 'warning', state: 'open', kind: 'stale', rule: 'stale', series_id: 100 + id, entity_id: place,
  subject: `series:${100 + id}`, title: `Station ${place}: ${quantity}: no new values`, place: `Station ${place}`, lat: 46, lon: 14.5,
  quantity, series_name: null as string | null, unit: null, threshold: null, label: 'no new values', opened_at: '2026-12-23T08:30:00Z', last_value: 6,
  evidence: { last_value_at: '2026-12-23T02:30:00+00:00' }, ...more,
}); // prettier-ignore
const station = (n: number, quantities: string[], more = {}) => ({
  entity_id: n, place: `Station ${n}`, lat: 46, lon: 14.5, kind: 'meteo', source: 'arso_live', cause: 'silent', whole: true,
  last_value_at: '2026-12-23T02:30:00Z', opened_at: '2026-12-23T08:30:00Z', level: 'warning', state: 'open', back: 0,
  alerts: quantities.map((q) => alert(n, q)), ...more,
}); // prettier-ignore

const setUp = () => {
  id = 0;
  const inside = [1, 2, 3, 4, 5].map((n) => station(n, ['air_temperature', 'relative_humidity']));
  const part = station(6, ['no2', 'nox'], { kind: 'air_quality', whole: false, back: 1 });
  const twice = station(5, ['wind_speed', 'wind_speed']);
  twice.alerts[1]!.series_name = 'Wind gust';
  inside[4] = twice;
  const missing = {
    count: 2,
    sources: [
      {
        source: 'arso_live', kind: 'meteo', silent: 5, stations: 104, first_at: '2026-12-18T20:40:00Z', last_at: '2026-12-23T07:30:00Z',
        opened_at: '2026-12-19T02:40:00Z', level: 'warning', state: 'open', alerts: [], places: inside,
      }, // prettier-ignore
    ],
    places: [part],
    attribution: [{ source: 'arso_live', title: 'ARSO live', attribution: 'Vir: ARSO' }],
  };
  const calls = stubApi({
    'GET /api/v1/events': { body: NOTHING },
    'GET /api/v1/forecasts/warnings': { body: NOTHING },
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/quantities': {
      body: { items: [{ code: 'no2', name: 'Nitrogen dioxide' }, { code: 'wind_speed', name: 'Wind speed' }, { code: 'nox', name: 'Nitrogen oxides' }, { code: 'air_temperature', name: 'Air temperature' }] },
    },
    'GET /api/v1/alerts': { body: NOTHING },
    'GET /api/v1/alerts/missing': { body: missing },
    'POST /api/v1/alerts/ack': { body: { acknowledged: [1] } },
  });
  return { calls, part, inside };
};

test('a source that lost many stations is one line, its stations are inside it, and one acknowledgement is for all', async () => {
  const { calls } = setUp();
  await renderApp('/alerts?class=data');
  const source = await screen.findByRole('button', { name: /ARSO: 5 of 104 weather stations without data/ });
  expect(source).toHaveTextContent('last values between 18 Dec 2026, 21:40 and 23 Dec 2026, 08:30');
  expect(screen.getByText('2 alerts')).toBeInTheDocument();
  expect(screen.queryByText('Station 1: no data')).not.toBeInTheDocument();
  // the measurements are not asked for one by one
  expect(calls.some((c) => new URL(c.url).pathname === '/api/v1/alerts' && c.url.includes('class=data'))).toBe(false);

  await userEvent.click(source);
  expect(screen.getAllByRole('button', { name: /Station \d: no data/ })).toHaveLength(5);
  // two measurements of one quantity go by their own names
  await userEvent.click(screen.getByRole('button', { name: /Station 5: no data/ }));
  expect(screen.getByRole('link', { name: 'Wind gust' })).toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', { name: /Station 5: no data/ }));
  await userEvent.type(screen.getByRole('textbox', { name: /Note/ }), 'ARSO knows');
  await userEvent.click(screen.getByRole('button', { name: 'Acknowledge' }));
  const post = await vi.waitFor(() => {
    const found = calls.find((c) => c.method === 'POST');
    if (!found) throw new Error('not yet');
    return found;
  });
  expect(new URL(post.url).pathname).toBe('/api/v1/alerts/ack');
  expect(await post.clone().json()).toEqual({ alert_ids: [1, 2, 3, 4, 5, 6, 7, 8, 13, 14], note: 'ARSO knows' });
});

test('a station that lacks a part names its measurements, and says how many are back', async () => {
  setUp();
  await renderApp('/alerts?class=data');
  const row = await screen.findByRole('button', { name: /Station 6: 2 measurements without new values/ });
  expect(row).toHaveTextContent('Nitrogen dioxide, Nitrogen oxides; 1 is back');
  await userEvent.click(row);
  const list = screen.getByRole('list', { name: 'Measurements that do not come' });
  expect(within(list).getByRole('link', { name: 'Nitrogen dioxide' })).toHaveAttribute('href', '/series/111');
});

test('an alert on a whole source has its name and its numbers', async () => {
  const t = (key: string, o: Record<string, unknown>) => `${key} ${String(o.silent)}/${String(o.live)}`;
  const { sourceTitle } = await import('./components/alerts/missing');
  const one = (title: string) => sourceTitle({ source: 'radioaktivnost', alerts: [{ title }] } as never, t as never);
  expect(one('radioaktivnost: 39 of 116 series without new values')).toBe('missing.series 39/116');
  expect(one('something else')).toBe('something else');
});

test('the number beside Operations counts lines, not measurements', async () => {
  setUp();
  await renderApp('/alerts?class=data');
  expect(await screen.findByText(/2 alerts on sensors and sources/)).toBeInTheDocument();
});

test('among the past alerts, the measurements that went and came back together are one line', () => {
  const past = { state: 'closed', closed_at: '2026-12-23T10:00:00Z' };
  const items = [alert(1, 'a', past), alert(1, 'b', past), alert(1, 'c', { ...past, closed_at: '2026-12-23T11:00:00Z' }), alert(2, 'a', past)];
  expect(incidents(items as never).map((g) => 1 + g.others.length)).toEqual([2, 1, 1]);
});
