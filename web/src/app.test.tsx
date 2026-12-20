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
    { name: 'arso_live', title: 'ARSO live', domain: 'weather', access_class: 'public', n_series: 12000, n_obs: 3000000 },
    { name: 'nap', title: 'NAP', domain: 'traffic', access_class: 'public', n_series: 340, n_obs: 400000 },
  ],
  total: { sources: 5, series: 98765, observations: 9876543210 },
};
const PUBLIC = {
  'GET /api/v1/ready': { body: READY },
  'GET /api/v1/sources': { body: SOURCES },
  'GET /api/v1/auth/providers': { body: { providers: ['github'] } },
};
const OPS: Page = { path: 'ops', label: 'nav.toggle', least: 'operator', element: <p>jobs and feeds</p> };

test('nobody sees the public page, with unit and time beside every number', async () => {
  stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: ANONYMOUS } });
  await renderApp('/');
  const lag = (await screen.findByText('Loader lag')).parentElement!;
  expect(within(lag).getByText('12')).toBeInTheDocument();
  expect(within(lag).getByText('s')).toBeInTheDocument();
  expect(lag.querySelector('time')).toHaveAttribute('datetime', READY.last_loaded);
  expect(await screen.findByText('12,340')).toBeInTheDocument(); // series of the two sources
  expect(screen.getByText('of 98,765')).toBeInTheDocument(); // and all there is
  // measurements, in few characters, the exact numbers in the title (compact forms differ a little between ICU versions)
  const values = screen.getByTitle('3,400,000 / 9,876,543,210');
  expect(values).toHaveTextContent(/3\.4\s?m/i);
  expect(values).toHaveTextContent(/of 9\.9\s?b/i);
  expect(screen.getByText(/open to everybody/)).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Log in' })).toHaveAttribute('href', '/login?next=%2F');
});

test('switching the language changes labels, number format and the language of the page and of requests', async () => {
  const calls = stubApi({ ...PUBLIC, 'GET /api/v1/auth/me': { body: ANONYMOUS } });
  await renderApp('/');
  await screen.findByText('12,340');
  await userEvent.click(screen.getByRole('button', { name: 'Language and theme' })); // the language is in a menu
  await userEvent.click(screen.getByRole('button', { name: 'Slovensko' }));
  expect(await screen.findByText('12.340')).toBeInTheDocument();
  expect(screen.getByRole('heading', { level: 1, name: 'Stanje' })).toBeInTheDocument();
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
    fail && /\/(sources|ready)$/.test(request.url)
      ? new Response(JSON.stringify({ title: 'Service Unavailable', status: 503 }), { status: 503 })
      : answer(request),
  );
  await renderApp('/');
  expect(await screen.findByText('The database does not answer.', {}, { timeout: 8000 })).toBeInTheDocument();
  const retry = (await screen.findAllByRole('button', { name: 'Try again' }, { timeout: 8000 })).at(-1)!;
  fail = false;
  await userEvent.click(retry);
  expect(await screen.findByText('12,340')).toBeInTheDocument();
}, 15000);

test('logging out sends the header the API asks for and forgets what was fetched', async () => {
  const calls = stubApi({
    ...PUBLIC,
    'GET /api/v1/auth/me': { body: person('admin', { role: 'analyst', pending_role: 'admin' }) },
    'POST /api/v1/auth/logout': { body: { status: 'ok' } },
  });
  await renderApp('/');
  expect(await screen.findByRole('link', { name: 'Enter the code' })).toHaveAttribute(
    'href',
    '/api/v1/auth/second-factor?next=%2F',
  );
  const before = calls.length;
  await userEvent.click(screen.getByRole('button', { name: /Menu of / }));
  await userEvent.click(screen.getByRole('button', { name: 'Log out' }));
  await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true));
  expect(calls.find((c) => c.method === 'POST')!.headers.get('X-Requested-With')).toBe('soca');
  await waitFor(() => expect(calls.slice(before).some((c) => c.url.endsWith('/auth/me'))).toBe(true));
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
  expect(new ApiError(404, { title: 'Not Found', status: 404, type: 'about:blank', detail: 'No such series.' }).message).toBe(
    'No such series.',
  );
});

test('a value without a number says so; an old one is marked; credits name the source', () => {
  const old = new Date(Date.now() - 7200_000).toISOString();
  const { container } = render(
    <>
      <Value label="Discharge" value={null} unit="m³/s" time={old} />
      <Value label="Level" value={212.4} unit="cm" time={old} staleAfterS={600} />
      <Attribution
        credits={[
          { source: 'arso_live', title: 'ARSO live', attribution: 'ARSO', licence: 'CC BY 4.0', licence_url: 'https://example.org/l' },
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
