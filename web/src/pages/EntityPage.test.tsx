import { screen, within } from '@testing-library/react';

import { person, renderApp, stubApi } from '../test/app';

const series = (id: number, source: string, quantity: string, variable: string, ts: string) => ({
  series_id: id, key: variable, source, quantity, variable, name: variable, unit: 'cm/s', statistic: 'mean', period_s: 1800, time_label: 'instant',
  kind: 'measured', access_class: 'restricted', last_ts: ts, latest: { ts, value: 7 },
});
const quantity = (code: string, name: string, setting: string) => ({ code, name, setting, unit: 'cm/s' });
const place = (items: object[]) => ({
  'GET /api/v1/auth/me': { body: person('analyst') },
  'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 1 } },
  'GET /api/v1/alerts': { body: { items: [], attribution: [] } },
  'GET /api/v1/quantities': {
    body: { items: [quantity('air_temperature', 'Air temperature', 'air'), quantity('sea_current_velocity', 'Sea current velocity', 'sea'), quantity('salinity', 'Salinity', 'sea')] },
  },
  'GET /api/v1/entities/5': {
    body: { entity_id: 5, name: 'OB Piran (NIB)', type: 'buoy', geom_quality: 'exact', attrs: {}, xrefs: [], relations: [], series: items, attribution: [] },
  },
});
const NOW = '2026-12-22T17:00:00Z';
const OLD = '2026-09-27T15:30:00Z';

test('a long list of one quantity stands behind one line, air and sea apart, with the way to the dashboard', async () => {
  const currents = Array.from({ length: 42 }, (_, i) => series(100 + i, 'nib_buoy', 'sea_current_velocity', `current ${i}`, OLD));
  stubApi(place([...currents, series(1, 'nib_buoy', 'air_temperature', 'air', OLD), series(2, 'nib_buoy', 'salinity', 'salt', NOW)]));
  await renderApp('/entities/5');
  const line = await screen.findByText(/42 series\. The newest value is of 27 Sep/);
  expect(line.closest('details')).not.toHaveAttribute('open');
  expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual([
    'In the air', 'Air temperature', 'In the sea', 'Salinity', 'Sea current velocity',
  ]);
  expect(screen.getByRole('link', { name: /See it as a picture/ })).toHaveAttribute('href', '/dashboards/buoy-vida');
  // the chart that is open is of what still reports
  const salt = screen.getByRole('heading', { name: 'Salinity' }).closest('div')!.parentElement!;
  expect(within(salt).getByRole('button', { name: 'Chart' })).toHaveAttribute('aria-pressed', 'true');
});

test('an ordinary place has neither headings nor folds nor a dashboard', async () => {
  stubApi(place([series(2, 'arso_live', 'salinity', 'salt', NOW)]));
  await renderApp('/entities/5');
  expect(await screen.findByRole('heading', { name: 'Salinity' })).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'In the sea' })).not.toBeInTheDocument();
  expect(document.querySelector('details')).toBeNull();
  expect(screen.queryByRole('link', { name: /See it as a picture/ })).not.toBeInTheDocument();
});
