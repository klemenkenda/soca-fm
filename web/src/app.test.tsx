import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { ApiError } from './api/client';
import { hasRole, safeNext } from './auth';
import { Attribution } from './components/Attribution';
import { Value } from './components/Value';
import { PAGES, type Page } from './pages';
import { ANONYMOUS, person, renderApp, stubApi } from './test/app';
import { render } from '@testing-library/react';

const READY = { status: 'ok', database: true, loader_lag_s: 12, last_loaded: new Date().toISOString() };
const SOURCES = {
  items: [
    {
      name: 'arso_live',
      title: 'ARSO live',
      domain: 'weather',
      access_class: 'public',
      n_series: 12000,
      n_obs: 3000000,
    },
    { name: 'nap', title: 'NAP', domain: 'traffic', access_class: 'public', n_series: 340, n_obs: 400000 },
  ],
  total: { sources: 5, series: 98765, road_sections: 4321, events: 1844033, buildings: 1173376, places: 31603, observations: 9876543210 },
};
const HOUR = new Date(Math.floor(Date.now() / 3_600_000) * 3_600_000);
const SUMMARY = {
  start: new Date(HOUR.getTime() - 86_400_000).toISOString(),
  end: new Date(HOUR.getTime() + 3_600_000).toISOString(),
  cell_deg: 0.05,
  by_hour: [
    { type: 'lightning', hour: HOUR.toISOString(), n: 40 },
    { type: 'intervention_fire', hour: HOUR.toISOString(), n: 3 },
  ],
  cells: [{ type: 'intervention_fire', lon: 14.5, lat: 46.05, n: 3 }],
};
const OVERVIEW = {
  'GET /api/v1/forecasts/warnings': { body: { items: [], next: null, attribution: [] } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [] } },
  'GET /api/v1/quantities': { body: { items: [{ code: 'air_temperature', name: 'Air temperature', unit: 'Cel' }] } },
  'GET /api/v1/latest': {
    body: {
      quantity: 'air_temperature',
      truncated: false,
      attribution: [],
      items: [
        {
          entity_id: 1,
          name: 'Ljubljana',
          type: 'monitoring_station',
          lon: 14.51,
          lat: 46.07,
          series_id: 7,
          unit: 'Cel',
          official: true,
          ts: HOUR.toISOString(),
          value: -2.5,
          alert_level: null,
          age_s: 600,
        },
        {
          entity_id: 2,
          name: 'Koper',
          type: 'monitoring_station',
          lon: 13.73,
          lat: 45.55,
          series_id: 8,
          unit: 'Cel',
          official: true,
          ts: HOUR.toISOString(),
          value: 6.2,
          alert_level: null,
          age_s: 900,
        },
        {
          entity_id: 3,
          name: 'Old gauge',
          type: 'monitoring_station',
          lon: 15.0,
          lat: 46.0,
          series_id: 9,
          unit: 'Cel',
          official: true,
          ts: '1999-01-01T00:00:00Z',
          value: 1,
          alert_level: null,
          age_s: 9e8,
        },
      ],
    },
  },
  'GET /api/v1/dashboards': { body: { items: [{ slug: 'events', title: 'Events' }] } },
  'GET /api/v1/growth': { body: { observations: [900000, 1261310, 1558386], events: [186, 257, 206] } },
  'GET /api/v1/events/summary': { body: SUMMARY },
  'GET /api/v1/events/types': {
    body: {
      items: [
        { code: 'intervention', parent: null, name: 'Intervention' },
        { code: 'intervention_fire', parent: 'intervention', name: 'Fire' },
        { code: 'lightning', parent: null, name: 'Lightning' },
      ],
    },
  },
  'GET /api/v1/events': {
    body: {
      items: [
        { event_id: 1, type: 'lightning', source: 'lightning', t_start: HOUR.toISOString(), severity: null, attrs: {} },
        { event_id: 2, type: 'intervention_fire', source: 'sos112', t_start: HOUR.toISOString(), severity: 4, lon: 15.26, lat: 46.23, attrs: { municipality: 'Celje', units: 12 } },
        { event_id: 3, type: 'intervention_assistance', source: 'sos112', t_start: HOUR.toISOString(), severity: 0, lon: 14.5, lat: 46, attrs: { municipality: 'Kranj' } },
      ],
      attribution: [],
    },
  },
};
const PUBLIC = {
  ...OVERVIEW,
  'GET /api/v1/ready': { body: READY },
  'GET /api/v1/sources': { body: SOURCES },
  'GET /api/v1/auth/providers': { body: { providers: ['github'] } },
};
const OPS: Page = { path: 'ops', label: 'nav.toggle', least: 'operator', element: <p>jobs and feeds</p> };

test('nobody sees the public page, with unit and time beside every number', async () => {
  stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: ANONYMOUS } });
  await renderApp('/now');
  expect(await screen.findByText(/^Live: newest data loaded/)).toHaveAttribute('datetime', READY.last_loaded);
  expect(await screen.findByText('12,340')).toBeInTheDocument(); // series of the two sources
  expect(screen.getByText('of 98,765')).toBeInTheDocument(); // and all there is
  // measurements, in few characters, the exact numbers in the title (compact forms differ a little between ICU versions)
  const values = screen.getByTitle('3,400,000 / 9,876,543,210');
  expect(values).toHaveTextContent(/3\.40M/);
  expect(values).toHaveTextContent(/of 9\.88B/);
  expect(screen.getByText(/open to everybody/)).toBeInTheDocument();
  // what the last day brought, against the day before
  expect(await screen.findByText('+1.56M in 24 h')).toBeInTheDocument();
  expect(screen.getByText(/▲ 24 % on the day before/)).toBeInTheDocument();
  expect(screen.getByText('+206 in 24 h').parentElement).toHaveTextContent('▼ 20 % on the day before');
  expect(screen.getByRole('link', { name: 'Log in' })).toHaveAttribute('href', '/login?next=%2F');
});

test('the overview maps the stations measured lately, counts the last day and lists what happened', async () => {
  const calls = stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: ANONYMOUS } });
  await renderApp('/now');
  expect(await screen.findByRole('heading', { level: 1, name: 'Slovenia now' })).toBeInTheDocument();
  // two stations are fresh, the old gauge is left out
  expect(await screen.findByText('2 stations, measured in the last day')).toBeInTheDocument();
  expect(
    screen.getByRole('img', { name: 'Map of Slovenia: Air temperature' }).querySelectorAll('circle[r="8"]'),
  ).toHaveLength(2);
  const table = screen.getByText('Show as a table').closest('details')!;
  expect(within(table).getByRole('link', { name: 'Koper' })).toHaveAttribute('href', '/series/8');
  expect(within(table).queryByText('Old gauge')).not.toBeInTheDocument();
  // the last day by kind, only what matters to everybody: neither lightning nor technical help
  const day = screen.getByRole('region', { name: 'Important events, last 24 hours' });
  expect(day).not.toHaveTextContent(/Lightning|Assistance/);
  expect(within(day).getByRole('link', { name: /^All events/ })).toHaveAttribute('href', '/dashboards/events');
  expect((await within(day).findAllByText('Fire')).find((x) => x.tagName === 'B')!.parentElement).toHaveTextContent('Fire: Celje');
  expect(within(day).getAllByText(/12 units/)[0]).toBeInTheDocument();
  const asked = calls.map((c) => new URL(c.url).searchParams).filter((q) => q.get('phase') && q.get('type') !== 'weather_condition'); // those are asked by the band
  expect(asked.map((q) => q.get('phase')).sort()).toEqual(['coming', 'now', 'over']);
  expect(asked.every((q) => q.getAll('type').includes('intervention_fire') && !q.getAll('type').some((x) => /assistance|medical|false_alarm|lightning|roadworks/.test(x)))).toBe(true);
  // the events layer draws the grid
  await userEvent.click(screen.getByRole('button', { name: 'Events' }));
  expect(screen.getByRole('img', { name: 'Map of Slovenia: Events' }).querySelectorAll('rect')).toHaveLength(1);
});

test('neighbours are dots on the map of now, but count in no number, scale or ranking of Slovenia', async () => {
  const latest = PUBLIC['GET /api/v1/latest'].body;
  const near = (id: number, name: string, country: string, lon: number, value: number) => ({ ...latest.items[0]!, entity_id: id, name, country, lon, lat: 46, series_id: id, value });
  const box = [[13, 45], [17, 45], [17, 47], [13, 47], [13, 45]];
  const legend = async (items: object[]) => {
    stubApi({
      ...PUBLIC,
      'GET /api/v1/auth/me': { body: ANONYMOUS },
      'GET /api/v1/map/base': { body: { country: null, municipalities: [], rivers: [], bands: [{ km: 10, geometry: { type: 'Polygon', coordinates: [box] } }] } },
      'GET /api/v1/latest': { body: { ...latest, items } },
    });
    const { unmount } = await renderApp('/now');
    await screen.findByText(/stations?, measured in the last day/);
    return { unmount, text: screen.getByRole('list', { name: 'Legend' }).textContent };
  };
  const alone = await legend(latest.items);
  alone.unmount();
  const both = await legend([near(21, 'Trieste', 'IT', 13.7, 24), ...latest.items, near(22, 'Klagenfurt', 'AT', 14.3, -19)]);
  expect(both.text).toBe(alone.text);
  expect(screen.getByText('2 stations, measured in the last day')).toBeInTheDocument();
  expect(screen.getByRole('img', { name: 'Map of Slovenia: Air temperature' }).querySelectorAll('circle[r="8"]')).toHaveLength(4);
  const table = screen.getByText('Show as a table').closest('details')!;
  expect(within(table).getAllByRole('link').map((a) => a.closest('td')!.textContent)).toEqual(['Koper', 'Ljubljana', 'Trieste (IT)', 'Klagenfurt (AT)']);
  both.unmount();
  // where only neighbours measure, they are what there is to show
  await legend([near(21, 'Trieste', 'IT', 13.7, 24)]);
  expect(screen.getByText('1 station, measured in the last day')).toBeInTheDocument();
});

test('switching the language changes labels, number format and the language of the page and of requests', async () => {
  const calls = stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: ANONYMOUS } });
  await renderApp('/now');
  await screen.findByText('12,340');
  await userEvent.click(screen.getByRole('button', { name: 'Language and theme' })); // the language is in a menu
  await userEvent.click(screen.getByRole('button', { name: 'Slovensko' }));
  expect(await screen.findByText('12.340')).toBeInTheDocument();
  expect(screen.getByRole('heading', { level: 1, name: 'Slovenija zdaj' })).toBeInTheDocument();
  expect(document.documentElement.lang).toBe('sl');
  expect(calls.at(-1)!.headers.get('Accept-Language')).toBe('sl');
});

test('a page for operators is not in the navigation of an analyst, and its address says no', async () => {
  stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: person('analyst') } });
  await renderApp('/ops', [PAGES[0]!, OPS]);
  expect(await screen.findByText(/You may not see this/)).toBeInTheDocument();
  expect(screen.queryByText('jobs and feeds')).not.toBeInTheDocument();
  expect(within(screen.getByRole('navigation')).queryByRole('link', { name: 'Menu' })).not.toBeInTheDocument();
  expect(screen.getByText('ana.novak')).toBeInTheDocument();
});

test('an operator has it; nobody is sent to log in and back', async () => {
  stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: person('operator') } });
  await renderApp('/ops', [PAGES[0]!, OPS]);
  expect(await screen.findByText('jobs and feeds')).toBeInTheDocument();
  expect(within(screen.getByRole('navigation')).getByRole('link', { name: 'Menu' })).toBeInTheDocument();

  stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: ANONYMOUS } });
  const { router } = await renderApp('/ops?x=1', [PAGES[0]!, OPS]);
  await waitFor(() => expect(router.state.location.pathname).toBe('/login'));
  expect(router.state.location.search).toBe('?next=%2Fops%3Fx%3D1');
  const link = await screen.findAllByRole('link', { name: 'Log in with GitHub' });
  expect(link.at(-1)).toHaveAttribute('href', '/api/v1/auth/login/github?next=%2Fops%3Fx%3D1');
});

test('a 401 from any request leads to the login page', async () => {
  stubApi({
    ...PUBLIC,
    'GET /api/v1/auth/me': { body: ANONYMOUS },
    'GET /api/v1/sources': { status: 401, body: { title: 'Unauthorized', status: 401 } },
  });
  const { router } = await renderApp('/');
  await waitFor(() => expect(router.state.location.pathname).toBe('/login'));
  expect(router.state.location.search).toBe('?next=%2F');
});

test('a failure offers to try again; a refusal says so', async () => {
  let fail = true;
  stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: ANONYMOUS } });
  const answer = globalThis.fetch;
  vi.stubGlobal('fetch', async (request: Request) =>
    fail && /\/(sources|ready)(\?|$)/.test(request.url)
      ? new Response(JSON.stringify({ title: 'Service Unavailable', status: 503 }), { status: 503 })
      : answer(request),
  );
  await renderApp('/now');
  expect(await screen.findByText('The database does not answer.', {}, { timeout: 8000 })).toBeInTheDocument();
  await screen.findAllByRole('button', { name: 'Try again' }, { timeout: 8000 });
  fail = false;
  // each request that has given up has its button; the other may still be waiting for its own last retry
  for (const retry of screen.getAllByRole('button', { name: 'Try again' })) await userEvent.click(retry);
  expect(await screen.findByText('12,340', {}, { timeout: 8000 })).toBeInTheDocument();
}, 25000);

test('logging out sends the header the API asks for and forgets what was fetched', async () => {
  const calls = stubApi({
    ...PUBLIC,
    'GET /api/v1/auth/me': { body: person('admin', { role: 'analyst', pending_role: 'admin' }) },
    'POST /api/v1/auth/logout': { body: { status: 'ok' } },
  });
  await renderApp('/');
  expect(await screen.findByRole('link', { name: 'Enter the code' })).toHaveAttribute(
    'href',
    '/login/code?next=%2F',
  );
  const before = calls.length;
  await userEvent.click(screen.getByRole('button', { name: /Menu of / }));
  await userEvent.click(screen.getByRole('button', { name: 'Log out' }));
  await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true));
  expect(calls.find((c) => c.method === 'POST')!.headers.get('X-Requested-With')).toBe('soca');
  await waitFor(() => expect(calls.slice(before).some((c) => c.url.endsWith('/auth/me'))).toBe(true));
});

test('the menu can be minimized to its icons and keeps the choice', async () => {
  localStorage.removeItem('soca-nav');
  stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: ANONYMOUS } });
  await renderApp('/');
  await userEvent.click(await screen.findByRole('button', { name: 'Minimize the menu' }));
  // the names stay for screen readers and in the hover
  expect(within(screen.getByRole('navigation')).getByRole('link', { name: 'Slovenia now' })).toHaveAttribute(
    'title',
    'Slovenia now',
  );
  expect(localStorage.getItem('soca-nav')).toBe('mini');
  await userEvent.click(screen.getByRole('button', { name: 'Expand the menu' }));
  expect(localStorage.getItem('soca-nav')).toBe('full');
});

test('roles are ordered; the way back after a login never leaves the site', () => {
  expect(hasRole(person('operator') as never, 'analyst')).toBe(true);
  expect(hasRole(person('viewer') as never, 'analyst')).toBe(false);
  expect(hasRole(ANONYMOUS as never, 'viewer')).toBe(false);
  expect(hasRole(undefined, undefined)).toBe(true);
  expect(safeNext('/ops?x=1')).toBe('/ops?x=1');
  for (const bad of ['//evil.example', 'https://evil.example', '/\\evil.example', '', null]) {
    expect(safeNext(bad)).toBe('/');
  }
  expect(
    new ApiError(404, { title: 'Not Found', status: 404, type: 'about:blank', detail: 'No such series.' }).message,
  ).toBe('No such series.');
});

test('a value without a number says so; an old one is marked; credits name the source', () => {
  const old = new Date(Date.now() - 7200_000).toISOString();
  const { container } = render(
    <>
      <Value label="Discharge" value={null} unit="m³/s" time={old} />
      <Value label="Level" value={212.4} unit="cm" time={old} staleAfterS={600} />
      <Attribution
        credits={[
          {
            source: 'arso_live',
            title: 'ARSO live',
            attribution: 'ARSO',
            licence: 'CC BY 4.0',
            licence_url: 'https://example.org/l',
          },
          { source: 'x', title: 'Other', licence: 'own', licence_url: 'javascript:alert(1)' },
        ]}
      />
    </>,
  );
  expect(screen.getByText('No data')).toBeInTheDocument();
  expect(screen.getByText(/older than expected: the last is from 2 hours ago/)).toBeInTheDocument();
  expect(container.querySelector('[data-stale]')).toHaveTextContent('212.4 cm');
  expect(screen.getByRole('link', { name: 'licence CC BY 4.0' })).toHaveAttribute('href', 'https://example.org/l');
  expect(screen.getAllByRole('link')).toHaveLength(1); // an address that is not of the web is no link
});

test('a day with more than a thousand events is asked for page by page, and what is still missing is said', async () => {
  // the API gives 1,000 at once and refuses to give more
  const fires = (n: number) => (request: Request) => {
    const q = new URL(request.url).searchParams;
    if (q.get('phase') || q.get('min_severity')) return { items: [], next: null, attribution: [] };
    const [from, limit] = [Number(q.get('cursor') ?? 0), Number(q.get('limit') ?? 100)];
    const items = Array.from({ length: Math.min(limit, n - from) }, (_, i) => ({
      event_id: from + i, type: 'intervention_fire', source: 'sos112', t_start: HOUR.toISOString(), severity: 0, magnitude: null, lon: 14.5, lat: 46, attrs: {},
    })); // prettier-ignore
    return { items, next: from + limit < n ? `${from + limit}` : null, attribution: [] };
  };
  const day = async () => within(await screen.findByRole('region', { name: 'Important events, last 24 hours' }));
  stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: ANONYMOUS }, 'GET /api/v1/events': { body: fires(2345) } });
  const { unmount } = await renderApp('/');
  expect(await (await day()).findByText('2,345')).toBeInTheDocument();
  expect((await day()).queryByText(/Only the newest/)).not.toBeInTheDocument();
  unmount();
  stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: ANONYMOUS }, 'GET /api/v1/events': { body: fires(12_000) } });
  await renderApp('/');
  expect(await (await day()).findByText('Only the newest events are counted (10,000); there were more.')).toBeInTheDocument();
});

test('the alerts page and the menu count all incidents of a day, not only the first thousand', async () => {
  const calls = stubApi({
    ...PUBLIC,
    'GET /api/v1/auth/me': { body: person('operator') },
    'GET /api/v1/alerts': { body: { items: [], next: null, attribution: [] } },
    'GET /api/v1/events': {
      body: (request: Request) => {
        const from = Number(new URL(request.url).searchParams.get('cursor') ?? 0);
        const items = Array.from({ length: Math.min(1000, 1234 - from) }, (_, i) => ({ event_id: from + i, type: 'intervention_fire', source: 'sos112', t_start: HOUR.toISOString(), severity: 0, magnitude: null, attrs: {} }));
        return { items, next: from === 0 ? '1000' : null, attribution: [] };
      },
    },
  });
  await renderApp('/alerts');
  expect(await screen.findByRole('heading', { level: 2, name: /1,234/ })).toBeInTheDocument();
  expect(calls.map((c) => new URL(c.url).searchParams).filter((q) => q.get('limit') === '1000').some((q) => q.get('cursor') === '1000')).toBe(true);
});
