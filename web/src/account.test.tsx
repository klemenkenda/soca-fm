// Logging in with a password, the invitation, the second factor, and people and groups.
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { ANONYMOUS, person, renderApp, stubApi } from './test/app';

const LISTS = {
  'GET /api/v1/auth/providers': { body: { providers: ['github'] } },
  'GET /api/v1/licences': { body: { items: [] } },
  'GET /api/v1/alerts': { body: { items: [], next: null } },
  'GET /api/v1/events': { body: { items: [], next: null, attribution: [] } },
  'GET /api/v1/event-types': { body: { items: [] } },
  'GET /api/v1/forecasts/warnings': { body: { items: [], next: null, attribution: [] } },
  'GET /api/v1/sources': {
    body: { items: [{ name: 'eles', title: 'ELES', access_class: 'restricted' }], total: { sources: 1 } },
  },
};
const VISITOR = { ...LISTS, 'GET /api/v1/auth/me': { body: ANONYMOUS } };
const ANA = {
  user_id: 2,
  login: 'ana',
  name: 'Ana A.',
  email: null,
  org: 'URSZR',
  role: 'viewer',
  data_class: 'public',
  enabled: true,
  created_at: '2026-12-21T08:00:00Z',
  last_login: null,
  providers: [],
  has_password: true,
  has_second_factor: false,
  groups: [],
};
const DUTY = {
  group_id: 5,
  name: 'Duty',
  description: null,
  created_at: '2026-12-21T08:00:00Z',
  members: [],
  sources: [{ source: 'eles', access_class: 'restricted' }],
};
const ADMIN = {
  ...LISTS,
  'GET /api/v1/auth/me': { body: person('admin') },
  'GET /api/v1/auth/users': { body: { items: [ANA] } },
  'GET /api/v1/auth/groups': { body: { items: [DUTY] } },
};
const sent = (calls: Request[], method: string, end: string) =>
  calls.find((c) => c.method === method && new URL(c.url).pathname.endsWith(end));

test('a password logs in and goes back to the page; a wrong one says so', async () => {
  const answers: Record<string, { status?: number; body: unknown }> = {
    ...VISITOR,
    'POST /api/v1/auth/password/login': { status: 403, body: { title: 'Forbidden', status: 403 } },
  };
  const calls = stubApi(answers);
  const { router } = await renderApp('/login?next=%2Faccount');
  await userEvent.type(await screen.findByLabelText('Username'), 'ana');
  await userEvent.type(screen.getByLabelText('Password'), 'not this one');
  const main = within(screen.getByRole('main'));
  await userEvent.click(main.getByRole('button', { name: 'Log in' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('is not right');
  expect(screen.getByLabelText('Password')).toHaveValue('');
  expect(main.getByRole('link', { name: 'Log in with GitHub' })).toHaveAttribute(
    'href',
    '/api/v1/auth/login/github?next=%2Faccount',
  );
  answers['POST /api/v1/auth/password/login'] = { body: { second_factor: false } };
  answers['GET /api/v1/auth/me'] = { body: person('viewer') };
  answers['GET /api/v1/auth/account'] = { body: ANA };
  await userEvent.type(screen.getByLabelText('Password'), 'bohinjsko-jezero');
  await userEvent.click(main.getByRole('button', { name: 'Log in' }));
  expect(await screen.findByRole('heading', { name: 'My account' })).toBeInTheDocument();
  expect(router.state.location.pathname).toBe('/account');
  expect(sent(calls, 'POST', '/password/login')!.headers.get('X-Requested-With')).toBe('soca');
});

test('an invited person chooses a password; the reason a weak one is refused is shown', async () => {
  const calls = stubApi({
    ...VISITOR,
    'GET /api/v1/auth/invitation': { body: { usable: true, login: 'ana' } },
    'POST /api/v1/auth/invitation': { status: 422, body: { title: 'x', status: 422, reason: 'common' } },
  });
  await renderApp('/login?invited=1');
  expect(await screen.findByRole('heading', { name: 'Welcome, ana' })).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText(/^New password/), 'password12');
  await userEvent.type(screen.getByLabelText('The same once more'), 'password1');
  await userEvent.click(screen.getByRole('button', { name: 'Save the password and log in' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('not the same');
  expect(sent(calls, 'POST', '/invitation')).toBeUndefined();
  await userEvent.type(screen.getByLabelText('The same once more'), '2');
  await userEvent.click(screen.getByRole('button', { name: 'Save the password and log in' }));
  expect(await screen.findByText(/among the first ones/)).toBeInTheDocument();
});

test('the second factor shows the key once and takes the code', async () => {
  const answers: Record<string, { status?: number; body: unknown }> = {
    ...LISTS,
    'GET /api/v1/auth/me': { body: person('analyst', { pending_role: 'admin' }) },
    'GET /api/v1/auth/account': { body: ANA },
    'GET /api/v1/auth/second-factor': { body: { state: 'enrol', key: 'ABCDEFGH', uri: 'otpauth://totp/x' } },
    'POST /api/v1/auth/second-factor': { status: 403, body: { title: 'x', status: 403 } },
  };
  stubApi(answers);
  const { router } = await renderApp('/login/code?next=%2Faccount');
  expect(await screen.findByText('ABCD EFGH')).toBeInTheDocument();
  expect(screen.getByRole('img', { name: /QR code/ })).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Not now' })).toHaveAttribute('href', '/account');
  await userEvent.type(screen.getByLabelText('Code'), '123456');
  await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('not accepted');
  answers['POST /api/v1/auth/second-factor'] = { body: { status: 'ok' } };
  await userEvent.type(screen.getByLabelText('Code'), '654321');
  await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
  await waitFor(() => expect(router.state.location.pathname).toBe('/account'));
});

test('the second factor is set up and turned off from the account, by those who may have one', async () => {
  const answers: Record<string, { status?: number; body: unknown }> = {
    ...LISTS,
    'GET /api/v1/auth/me': { body: person('admin') },
    'GET /api/v1/auth/account': { body: { ...ANA, role: 'admin', has_second_factor: false } },
    'DELETE /api/v1/auth/second-factor': { body: { status: 'ok' } },
  };
  const calls = stubApi(answers);
  const first = await renderApp('/account');
  const link = await screen.findByRole('link', { name: 'Set it up' });
  expect(link).toHaveAttribute('href', '/login/code?next=%2Faccount');
  first.unmount();
  answers['GET /api/v1/auth/account'] = { body: { ...ANA, role: 'admin', has_second_factor: true } };
  const second = await renderApp('/account');
  await userEvent.click(await screen.findByRole('button', { name: 'Turn it off' }));
  expect(sent(calls, 'DELETE', '/second-factor')).toBeUndefined(); // asks once more
  await userEvent.click(screen.getByRole('button', { name: 'Turn it off' }));
  await waitFor(() => expect(sent(calls, 'DELETE', '/second-factor')).toBeDefined());
  second.unmount();
  answers['GET /api/v1/auth/account'] = { body: { ...ANA, role: 'viewer' } };
  await renderApp('/account');
  expect(await screen.findByRole('heading', { name: 'My account' })).toBeInTheDocument();
  expect(screen.queryByRole('region', { name: 'Second factor' })).not.toBeInTheDocument();
});

test('an admin adds a person and puts one into a group, from the menu of the person', async () => {
  const link = 'https://twin.example/api/v1/auth/invite/abc';
  const calls = stubApi({
    ...ADMIN,
    'GET /api/v1/auth/account': { body: ANA },
    'POST /api/v1/auth/users': { body: { user_id: 3 } },
    'POST /api/v1/auth/users/3/invite': { body: { link, valid_days: 7 } },
    'PUT /api/v1/auth/groups/5/members/2': { body: { status: 'ok' } },
  });
  await renderApp('/account');
  await userEvent.click(await screen.findByRole('button', { name: /Menu of / }));
  await userEvent.click(screen.getByRole('link', { name: 'People and groups' }));
  await userEvent.click(await screen.findByRole('button', { name: 'ana' }));
  await userEvent.click(await screen.findByRole('checkbox', { name: 'Duty' }));
  await waitFor(() => expect(sent(calls, 'PUT', '/groups/5/members/2')).toBeDefined());

  await userEvent.click(screen.getByRole('button', { name: 'Add a person' }));
  const form = within(screen.getByRole('region', { name: 'Add a person' }));
  await userEvent.type(form.getByLabelText(/^Username/), 'jan');
  await userEvent.type(form.getByLabelText('Name'), 'Jan J.');
  await userEvent.type(form.getByLabelText('Institution'), 'IJS');
  await userEvent.selectOptions(form.getByLabelText(/^Role/), 'analyst');
  await userEvent.click(form.getByRole('button', { name: 'Create and get the link' }));
  expect(await screen.findByLabelText('One-time link')).toHaveValue(link);
  expect(await sent(calls, 'POST', '/auth/users')!.clone().json()).toMatchObject({ login: 'jan', role: 'analyst' });
});

test('a group closes a source; switching somebody off asks first; others do not get in', async () => {
  const calls = stubApi({
    ...ADMIN,
    'DELETE /api/v1/auth/grants': { body: { status: 'ok' } },
    'PATCH /api/v1/auth/users/2': { body: { status: 'ok' } },
  });
  const { unmount } = await renderApp('/people?tab=groups');
  await userEvent.click(await screen.findByRole('button', { name: /^Close ELES|^Close eles/ }));
  await waitFor(() => expect(sent(calls, 'DELETE', '/grants')!.url).toContain('group_id=5'));
  await userEvent.click(screen.getByRole('button', { name: 'People' }));
  await userEvent.click(await screen.findByRole('button', { name: 'ana' }));
  await userEvent.click(screen.getByRole('button', { name: 'Switch off' }));
  expect(sent(calls, 'PATCH', '/users/2')).toBeUndefined();
  await userEvent.click(
    within(screen.getByRole('group', { name: /logged out/ })).getByRole('button', { name: 'Switch off' }),
  );
  await waitFor(() => expect(sent(calls, 'PATCH', '/users/2')).toBeDefined());
  unmount();
  stubApi({ ...ADMIN, 'GET /api/v1/auth/me': { body: person('operator') } });
  await renderApp('/people');
  expect(await screen.findByText(/You may not see this/)).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'People and groups' })).toBeNull();
});
