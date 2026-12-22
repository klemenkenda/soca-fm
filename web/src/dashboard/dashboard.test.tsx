import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';

import { ANONYMOUS, person, renderApp, stubApi } from '../test/app';
import { append, moveTo, resizeTo, settle, type Place } from './layout';
import { Markdown } from './Markdown';
import { slugOf } from './spec';

const at = (layout: Place[], id: string) => {
  const p = layout.find((q) => q.id === id)!;
  return [p.x, p.y, p.w, p.h];
};
const overlaps = (l: Place[]) =>
  l.some((a, i) =>
    l.slice(i + 1).some((b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h),
  );
const TWO: Place[] = [
  { id: 'a', x: 0, y: 0, w: 6, h: 4 },
  { id: 'b', x: 6, y: 0, w: 6, h: 4 },
];

describe('the layout', () => {
  test('a widget moved onto another pushes it down, and nothing overlaps', () => {
    const l = moveTo(TWO, 'b', 0, 0);
    expect(at(l, 'b')).toEqual([0, 0, 6, 4]);
    expect(at(l, 'a')).toEqual([0, 4, 6, 4]);
    expect(overlaps(l)).toBe(false);
  });

  test('stays inside the 12 columns, and holes close', () => {
    expect(at(moveTo(TWO, 'a', 99, 0), 'a')).toEqual([6, 0, 6, 4]);
    expect(at(resizeTo(TWO, 'b', 99, 0), 'b')).toEqual([6, 0, 6, 1]);
    expect(at(settle([{ id: 'c', x: 2, y: 9, w: 3, h: 2 }]), 'c')).toEqual([2, 0, 3, 2]);
  });

  test('a new widget goes into the first gap it fits in, else below the others', () => {
    expect(at(append([TWO[0]!], 'c', 4, 2), 'c')).toEqual([6, 0, 4, 2]);
    expect(at(append(TWO, 'c', 4, 2), 'c')).toEqual([0, 4, 4, 2]);
  });
});

test('Markdown becomes elements; HTML and links that run code stay text', () => {
  const text =
    '# Duty\nCall **ARSO** at [the page](https://example.org).\n- one\n- [two](/alerts)\n\n<img src=x onerror=alert(1)> [x](javascript:alert(1)) [y](//evil.example)';
  const { container } = render(<Markdown text={text} />, { wrapper: MemoryRouter });
  expect(screen.getByRole('heading', { name: 'Duty' })).toBeInTheDocument();
  expect(screen.getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['https://example.org', '/alerts']);
  expect(screen.getAllByRole('listitem')).toHaveLength(2);
  expect(container.querySelector('img')).toBeNull();
  expect(container.textContent).toContain('<img src=x');
});

test('a name for the address', () => {
  expect(slugOf('Reke, Šmarje in Žiče!')).toBe('reke-smarje-in-zice');
});

const DASHBOARD = {
  slug: 'duty',
  title: 'Duty',
  title_en: 'Duty',
  title_sl: 'Dežurstvo',
  access_class: 'public',
  version: 3,
  updated_at: '2026-12-21T06:00:00Z',
  may_edit: false,
  spec: {
    layout: [{ id: 'w1', x: 0, y: 0, w: 4, h: 2 }],
    filters: { period: '7d' },
    widgets: { w1: { type: 'text', md_en: 'Call the **officer**.', md_sl: 'Pokličite **dežurnega**.' } },
  },
};

test('a dashboard is shown to a visitor without its editor', async () => {
  stubApi({
    'GET /api/v1/auth/me': { body: ANONYMOUS },
    'GET /api/v1/quantities': { body: { items: [] } },
    'GET /api/v1/dashboards/duty': { body: DASHBOARD },
  });
  await renderApp('/dashboards/duty?edit=1');
  expect(await screen.findByRole('heading', { level: 1, name: 'Duty' })).toBeInTheDocument();
  expect(screen.getByText('officer')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument();
});

test('a ranking of Slovenia leaves out the stations abroad', async () => {
  const place = (id: number, name: string, value: number, country: string | null) => ({
    entity_id: id, name, type: 'monitoring_station', country, lon: 14.5, lat: 46.1, series_id: id, ts: new Date().toISOString(),
    value, unit: 'Cel', official: false, age_s: 60, alert_level: null,
  });
  stubApi({
    'GET /api/v1/auth/me': { body: ANONYMOUS },
    'GET /api/v1/quantities': { body: { items: [{ code: 'air_temperature', name: 'Air temperature', unit: 'Cel' }] } },
    'GET /api/v1/latest': { body: { quantity: 'air_temperature', truncated: false, attribution: [], items: [place(1, 'Sonnblick', -12, 'AT'), place(2, 'Kredarica', -8, null)] } },
    'GET /api/v1/dashboards/open': {
      body: {
        ...DASHBOARD, slug: 'open',
        spec: { filters: {}, layout: [{ id: 'cold', x: 0, y: 0, w: 6, h: 4 }], widgets: { cold: { type: 'ranking', quantity: 'air_temperature', order: 'lowest', top: 5 } } },
      },
    },
  });
  await renderApp('/dashboards/open');
  expect(await screen.findByRole('link', { name: 'Kredarica' })).toBeInTheDocument();
  expect(screen.queryByText('Sonnblick')).not.toBeInTheDocument();
});

test('somebody else saved it: the editor says so and keeps the changes', async () => {
  const calls = stubApi({
    'GET /api/v1/auth/me': { body: person('analyst') },
    'GET /api/v1/quantities': { body: { items: [] } },
    'GET /api/v1/dashboards/duty': { body: { ...DASHBOARD, access_class: 'internal', may_edit: true } },
    'GET /api/v1/dashboards/duty/versions': { body: { items: [] } },
    'PUT /api/v1/dashboards/duty': { status: 409, body: { title: 'Conflict', status: 409 } },
  });
  const user = userEvent.setup();
  await renderApp('/dashboards/duty?edit=1');
  const title = await screen.findByRole('textbox', { name: 'Title in English' });
  await user.type(title, ' desk');
  await user.click(screen.getByRole('button', { name: 'Save' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Somebody saved this dashboard in the meantime');
  expect(title).toHaveValue('Duty desk');
  const put = calls.find((c) => c.method === 'PUT')!;
  expect(await put.json()).toMatchObject({ version: 3, title_en: 'Duty desk', spec: DASHBOARD.spec });
  // leaving asks first
  await user.click(screen.getByRole('button', { name: 'Leave without saving' }));
  expect(screen.getByText('Discard the changes?')).toBeInTheDocument();
});
