// The portal of an organisation: who sees it, what of the country is shown on it, and in which order.
import { act, cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { ANONYMOUS, person, renderApp, stubApi } from '../test/app';
import { areaAt, nearby, useOrg, type Org } from './context';
import { BOARDS } from './boards';
import { pagesOf } from './OrgPortal';

const square = (x: number, y: number) => ({ type: 'Polygon', coordinates: [[[x, y], [x + 0.2, y], [x + 0.2, y + 0.2], [x, y + 0.2], [x, y]]] });
const ANSWER = {
  slug: 'example', title: 'Example', municipality: { entity_id: 1, name: 'Example' }, neighbours: [{ entity_id: 2, name: 'Next', border: square(14.2, 46) }],
  bbox: [14, 46, 14.2, 46.2], bbox_around: [14, 46, 14.4, 46.2], border: square(14, 46), dashboards: ['second', 'first', 'hidden'], modules: ['dashboards', 'unknown', 'forecasts'],
  emblem: { url: '/api/v1/org/example/emblem', alt: 'The emblem of Example' },
}; // prettier-ignore
const NOW = new Date().toISOString();
const latest = (id: number, name: string, lon: number, value: number) => ({ entity_id: id, name, type: 'gauge', lon, lat: 46.1, series_id: id * 10, unit: 'cm', official: true, ts: NOW, value, alert_level: null, age_s: 300 });
const alert = (id: number, title: string, lon: number) => ({
  alert_id: id, class: 'hazard', kind: 'threshold', level: 'warning', state: 'open', title, label: title, rule: 'r', subject: `series:${id}`, opened_at: NOW, evidence: {}, lon, lat: 46.1, quantity: 'water_level', place: title,
}); // prettier-ignore
const event = (id: number, type: string, at: object) => ({ event_id: id, type, source: 'x', ext_id: String(id), t_start: NOW, first_seen: NOW, last_seen: NOW, severity: 1, attrs: {}, ...at });
const station = (id: number, name: string, municipality_id: number, state: string) => ({ entity_id: id, name, type: 'gauge', kind: null, lon: 14.1, lat: 46.1, municipality_id, state, last_ts: NOW, silent_since: state === 'silent' ? NOW : null, sources: [], series: [] });
const gauge = (id: number, name: string, municipality_id: number, last_value: number) => ({
  ...station(id, name, municipality_id, 'works'),
  series: [{ series_id: id * 10, source: 'x', quantity: 'water_level', quantity_name: null, variable: null, name: null, unit: 'cm', state: 'works', reason: null, last_ts: NOW, last_value, flag: null, interval_s: 1800, alerts: [] }],
}); // prettier-ignore
const empty = { items: [], next: null, attribution: [] };
const card = (slug: string) => ({ slug, title: `Board ${slug}`, about: null, category: 'other', draft: false, quantities: [] });

const TABLE = {
  'GET /api/v1/auth/me': { body: person('viewer', { orgs: [{ slug: 'example', title: 'Example' }] }) },
  'GET /api/v1/news': { body: { unread: 0, items: [] } },
  'GET /api/v1/org/example': { body: ANSWER },
  'GET /api/v1/org/example/sensors': { body: { at: NOW, area: 'around', totals: {}, alerts_shown: false, attribution: [], stations: [station(5, 'Silent beside', 2, 'silent'), station(6, 'Silent here', 1, 'silent'), station(7, 'Well', 1, 'works'), gauge(3, 'Gauge beside', 2, 120), gauge(4, 'Gauge here', 1, 80)] } },
  'GET /api/v1/map/base': { body: { country: null, municipalities: [{ entity_id: 2, name: 'Next', geometry: square(14.2, 46) }], rivers: [] } },
  'GET /api/v1/quantities': { body: { items: [] } },
  'GET /api/v1/alerts': { body: { ...empty, items: [alert(1, 'Far away', 15.5), alert(2, 'High water beside', 14.3), alert(3, 'High water here', 14.1)] } },
  'GET /api/v1/forecasts/warnings': { body: empty },
  // ARSO's warnings are asked for at the same address, with their outlines
  'GET /api/v1/events': { body: (r: Request) => new URL(r.url).searchParams.get('format') === 'geojson' ? { type: 'FeatureCollection', features: [], attribution: [] } : { ...empty, items: [event(1, 'intervention_fire', { entity_id: 1 }), event(2, 'intervention_fire', { lon: 15.5, lat: 46.1 })] } },
  'GET /api/v1/events/types': { body: { items: [] } },
  'GET /api/v1/sources': { body: { items: [], next: null } },
  'GET /api/v1/rivers/travel-times': { body: { step_minutes: 30, reckoned_at: NOW, attribution: [], items: [{ from_gauge: { entity_id: 30, name: 'Gauge above', newest: [{ quantity: 'discharge', series_id: 300, value: 4.2, unit: 'm3/s', ts: NOW }] }, to_gauge: { entity_id: 4, name: 'Gauge here', newest: [] }, waves: 20, lower_first: 1, hours: { median: 3.5, low: 3, high: 4.5 }, below_hours: null, spans: [] }] } },
  'GET /api/v1/latest': { body: (r: Request) => ({ truncated: false, attribution: [], items: new URL(r.url).searchParams.get('quantity') === 'pm10' ? [latest(8, 'Dust beside', 14.3, 21)] : [] }) },
  'GET /api/v1/dashboards': { body: { may_create: false, items: [card('first'), card('other'), card('second')] } },
}; // prettier-ignore

test('the overview shows what lies there, the neighbours only when they are added, and nothing of elsewhere', async () => {
  const calls = stubApi(TABLE);
  await renderApp('/org/example');
  expect(await screen.findByRole('heading', { level: 1, name: 'Example' })).toBeVisible();
  expect(screen.getByRole('img', { name: 'The emblem of Example' })).toHaveAttribute('src', '/api/v1/org/example/emblem');
  const rivers = await screen.findByRole('region', { name: 'Rivers and streams now' });
  const gauges = async () => (await within(rivers).findAllByRole('link', { name: /^Gauge (here|beside)/ })).map((g) => g.textContent);
  expect(await gauges()).toEqual(['Gauge here']);
  // what a member sees in this area only is not given without naming it
  const asked = (of: string) => {
    for (const path of ['/api/v1/alerts', '/api/v1/forecasts/warnings', '/api/v1/events'])
      expect(calls.map((c) => new URL(c.url)).some((u) => u.pathname === path && u.searchParams.getAll('municipality').join() === of), path).toBe(true);
  };
  asked('1');
  // but for the air, which is always that of the neighbours too
  const latestOf = calls.map((c) => new URL(c.url)).filter((u) => u.pathname === '/api/v1/latest').map((u) => u.searchParams.getAll('municipality').join());
  expect(new Set(latestOf)).toEqual(new Set(['1,2']));
  const warnings = screen.getByRole('region', { name: 'Warnings' });
  expect(await within(warnings).findByText(/High water here/)).toBeInTheDocument();
  expect(within(warnings).queryByText(/Far away|beside/)).toBeNull();
  // the gauge above it stands there always, with the usual time and not as one of its own
  const above = await within(rivers).findByRole('region', { name: 'Upstream' });
  expect(above).toHaveTextContent('Gauge above high water usually takes about 3.5 h from here to Gauge here');
  // the air of the neighbours too
  const air = screen.getByRole('region', { name: 'Dust in the air now' });
  expect(await within(air).findByRole('link', { name: 'Dust beside' })).toBeInTheDocument();
  // beside the map: what goes on, what was, and further back with a click
  const before = screen.getByRole('region', { name: 'Previous events' });
  await waitFor(() => expect(within(before).getAllByRole('listitem').length).toBeGreaterThan(0));
  const starts = () => new Set(calls.map((c) => new URL(c.url).searchParams).filter((q) => q.get('phase') === 'over').map((q) => q.get('start')));
  expect(starts().size).toBe(1);
  await userEvent.click(within(before).getByRole('button', { name: 'Show older' }));
  await waitFor(() => expect(starts().size).toBe(2));
  const silent = screen.getByRole('region', { name: 'Stations that have gone silent' });
  const quiet = async () => (await within(silent).findAllByRole('link')).map((l) => l.textContent);
  expect(await quiet()).toEqual(['Silent here']);

  await userEvent.click(screen.getByRole('checkbox', { name: 'With the neighbouring municipalities' }));
  await waitFor(async () => expect(await gauges()).toEqual(['Gauge here', 'Gauge beside']));
  await waitFor(async () => expect(await quiet()).toEqual(['Silent here', 'Silent beside']));
  expect(await within(warnings).findByText(/High water beside/)).toBeInTheDocument();
  expect(within(warnings).queryByText(/Far away/)).toBeNull();
  asked('1,2');
});

test('the first page says whose power cuts are not there, also of a neighbour once it is added', async () => {
  const of = (company: string, municipality: number, covered: boolean) => ({ company, covered, municipalities: [municipality], part: [] });
  stubApi({ ...TABLE, 'GET /api/v1/org/example': { body: { ...ANSWER, distributors: [of('Elektro Here', 1, true), of('Elektro There', 2, false)] } } });
  await renderApp('/org/example');
  expect(await screen.findByRole('region', { name: 'Now and ahead' })).not.toHaveTextContent('power cuts of Elektro');
  await userEvent.click(screen.getByRole('checkbox', { name: 'With the neighbouring municipalities' }));
  await waitFor(() => expect(screen.getByRole('region', { name: 'Now and ahead' })).toHaveTextContent('We do not have the power cuts of Elektro There here: Next.'));
});

test('works on the roads without an end are one line under what matters', async () => {
  const works = [1, 2, 3, 4].map((i) => event(10 + i, 'roadworks', { entity_id: 1, attrs: { road: `R${i}` } }));
  const phase = (r: Request) => new URL(r.url).searchParams.get('phase');
  stubApi({ ...TABLE, 'GET /api/v1/events': { body: (r: Request) => (new URL(r.url).searchParams.get('format') === 'geojson' ? { type: 'FeatureCollection', features: [], attribution: [] } : { ...empty, items: phase(r) === 'now' ? [...works, event(1, 'intervention_fire', { entity_id: 1 })] : [] }) } });
  await renderApp('/org/example');
  const ahead = await screen.findByRole('region', { name: 'Now and ahead' });
  const works_ = await within(ahead).findByText('Roadworks: 4');
  const links = within(ahead).getAllByRole('link');
  expect(links).toHaveLength(2);
  expect(links[1]).toContainElement(works_);
  expect(links[1]).toHaveTextContent(/R1.*R2.*R3.* \+1$/);
  expect(links[1]!.getAttribute('href')).toContain('/org/example/events?type=roadworks');
});

test('a long list of sensors is read page by page, and no station twice', async () => {
  const page = (next: string | null, ...stations: object[]) => ({ at: NOW, area: 'around', totals: {}, alerts_shown: false, attribution: [], stations, next });
  const calls = stubApi({
    ...TABLE,
    'GET /api/v1/org/example/sensors': {
      body: (r: Request) =>
        new URL(r.url).searchParams.get('cursor') === 'two'
          ? page(null, station(6, 'Silent here', 1, 'silent'), station(8, 'Silent on the second page', 1, 'silent'))
          : page('two', station(6, 'Silent here', 1, 'silent')),
    },
  });
  await renderApp('/org/example');
  const silent = await screen.findByRole('region', { name: 'Stations that have gone silent' });
  expect((await within(silent).findAllByRole('link')).map((l) => l.textContent)).toEqual(['Silent here', 'Silent on the second page']);
  expect(calls.filter((c) => new URL(c.url).pathname === '/api/v1/org/example/sensors')).toHaveLength(2);
});

test('its dashboards come in its own order, and one that the reader may not see is left out', async () => {
  stubApi(TABLE);
  await renderApp('/org/example/dashboards');
  const links = await screen.findAllByRole('link', { name: /^Board / });
  expect(links.map((l) => l.textContent)).toEqual(['Board second', 'Board first']);
});

test('its own dashboards: a card with how it is now, the same sentence on the page, and the neighbours only below it', async () => {
  const Below = () => <p>Below: {useOrg().ids.join()}</p>;
  BOARDS.push(
    { name: 'made', label: 'Made here', icon: 'river', useNow: () => ({ state: 'ok', tone: 'ok', text: `All is calm in ${useOrg().ids.join()}` }), Page: Below },
    { name: 'empty', label: 'Nothing there', icon: 'river', useNow: () => ({ state: 'none' }), Page: Below },
    { name: 'not-named', label: 'Of another portal', icon: 'river', useNow: () => ({ state: 'ok', text: 'x' }), Page: Below },
  ); // prettier-ignore
  try {
    stubApi({ ...TABLE, 'GET /api/v1/org/example': { body: { ...ANSWER, boards: ['empty', 'of-a-later-version', 'made'] } } });
    const { router } = await renderApp('/org/example/dashboards');
    const cards = await screen.findByRole('list', { name: 'Made for this municipality' });
    expect(within(cards).getAllByRole('link').map((l) => l.getAttribute('href'))).toEqual(['/org/example/dashboards/made']);
    expect(within(cards).getByText('All is calm in 1')).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: 'Board first' })).toBeInTheDocument(); // the general ones stay
    await userEvent.click(within(cards).getByRole('link', { name: 'Made here' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Made here' })).toBeVisible();
    expect(screen.getByText('All is calm in 1')).toBeInTheDocument();
    expect(await screen.findByText('Below: 1')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', { name: 'With the neighbouring municipalities' }));
    expect(await screen.findByText('Below: 1,2')).toBeInTheDocument();
    expect(screen.getByText('All is calm in 1')).toBeInTheDocument();
    await act(() => router.navigate('/org/example/dashboards/empty'));
    expect(await screen.findByText('There are no such data in this municipality.')).toBeVisible();
    expect(screen.queryByText(/^Below/)).toBeNull();
  } finally {
    BOARDS.splice(-3);
  }
});

test('without gauges there is no card for the rivers, and without any dashboard the page says so', async () => {
  const travel = (items: object[]) => ({ 'GET /api/v1/rivers/travel-times': { body: { step_minutes: 30, reckoned_at: null, items, attribution: [] } } });
  const none = { 'GET /api/v1/org/example': { body: { ...ANSWER, boards: ['floods'] } }, 'GET /api/v1/dashboards': { body: { may_create: false, items: [] } } };
  stubApi({ ...TABLE, ...none, ...travel([]) });
  await renderApp('/org/example/dashboards');
  expect(await screen.findByText('No dashboard has been chosen yet.')).toBeVisible();
  expect(screen.queryByRole('link', { name: 'Rivers and floods' })).toBeNull();
  cleanup();
  const gauge = (entity_id: number, name: string) => ({ entity_id, name, newest: [] });
  stubApi({ ...TABLE, ...none, ...travel([{ from_gauge: gauge(1, 'Upper'), to_gauge: gauge(2, 'Lower'), waves: 0, lower_first: null, hours: null, below_hours: null, spans: [] }]), 'GET /api/v1/forecasts/rivers/series': { body: { group: 'rivers', items: [], attribution: [] } } });
  await renderApp('/org/example/dashboards');
  expect(await screen.findByRole('link', { name: 'Rivers and floods' })).toHaveAttribute('href', '/org/example/dashboards/floods');
  expect(screen.queryByText('No dashboard has been chosen yet.')).toBeNull();
});

test('somebody else is told that there is no such page', async () => {
  stubApi({ ...TABLE, 'GET /api/v1/org/example': { status: 404, body: { title: 'Not found', status: 404 } } });
  await renderApp('/org/example');
  expect(await screen.findByText('There is no such page.')).toBeVisible();
  expect(screen.queryByRole('heading', { name: 'Example' })).toBeNull();
});

test('the menu has the pages of the portal, and the tab its name', async () => {
  stubApi(TABLE);
  await renderApp('/org/example');
  const menu = await screen.findByRole('navigation', { name: 'Main menu' });
  const links = within(menu).getAllByRole('link');
  expect(links.map((l) => l.getAttribute('href'))).toEqual(['/org/example', '/org/example/alerts', '/org/example/events', '/org/example/dashboards', '/org/example/forecasts', '/org/example/licences']);
  await waitFor(() => expect(document.title).toBe('SOCA-DT · Example'));
  expect(screen.queryByRole('link', { name: 'The whole of SOCA-DT' })).toBeNull();
});

test('the menu of the whole site names no portal, not even to its member', async () => {
  stubApi({ ...TABLE, 'GET /api/v1/sources': { body: { items: [], next: null } } });
  await renderApp('/licences');
  const menu = await screen.findByRole('navigation', { name: 'Main menu' });
  expect(await within(menu).findByRole('link', { name: 'Scenarios' })).toBeInTheDocument(); // it is known who reads
  expect(within(menu).queryByRole('link', { name: 'Example' })).toBeNull();
});

test('a member comes to the portal from the first page, an operator does not and has a way back from it', async () => {
  stubApi(TABLE);
  const { router } = await renderApp('/');
  await waitFor(() => expect(router.state.location.pathname).toBe('/org/example'));
  cleanup();
  stubApi({ ...TABLE, 'GET /api/v1/auth/me': { body: person('operator', { orgs: [{ slug: 'example', title: 'Example' }] }) } });
  const whole = await renderApp('/org/example');
  expect(await screen.findByRole('link', { name: 'The whole of SOCA-DT' })).toHaveAttribute('href', '/');
  await act(() => whole.router.navigate('/'));
  expect(whole.router.state.location.pathname).toBe('/');
});

test('a member of several chooses one', async () => {
  stubApi({ ...TABLE, 'GET /api/v1/auth/me': { body: person('viewer', { orgs: [{ slug: 'example', title: 'Example' }, { slug: 'other', title: 'Other' }] }) } });
  await renderApp('/');
  const main = await screen.findByRole('main');
  expect((await within(main).findAllByRole('link')).map((l) => l.getAttribute('href'))).toEqual(['/org/example', '/org/other']);
});

test('a visitor gets the login there, the same for every address, and the portal is not asked for', async () => {
  const seen: string[] = [];
  for (const slug of ['example', 'no-such']) {
    const calls = stubApi({ ...TABLE, 'GET /api/v1/auth/me': { body: ANONYMOUS }, 'GET /api/v1/auth/providers': { body: { providers: [] } } });
    const { router } = await renderApp(`/org/${slug}`);
    expect(await screen.findByLabelText('Password')).toBeVisible();
    expect(router.state.location.pathname).toBe(`/org/${slug}`);
    expect(calls.some((c) => c.url.includes('/api/v1/org/'))).toBe(false);
    seen.push(screen.getByRole('main').textContent ?? '');
    cleanup();
  }
  expect(seen[0]).toBe(seen[1]);
});

test('data and licences: only what the portal draws from, with what each gives there', async () => {
  const none = { publisher: null, licence: null, licence_url: null, attribution: null, citations: [], originals: [], restricted: false, measures: [], reports: [], n_places: 0, n_places_around: 0, n_events: 0, n_objects: 0, last_ts: null, used_for: [] };
  const items = [
    { ...none, name: 'a', title: 'Dust sensors', publisher: 'An owner', licence: 'CC BY 4.0', licence_url: 'https://example.org/cc', restricted: true, measures: ['PM10', 'PM2.5', 'Noise', 'Wind', 'Rain', 'Humidity', 'Pressure'], n_places: 2, n_places_around: 1, last_ts: NOW },
    { ...none, name: 'b', title: 'Roads', n_objects: 1234, used_for: ['map'] },
  ]; // prettier-ignore
  stubApi({ ...TABLE, 'GET /api/v1/org/example/sources': { body: { items } } }); // the sources of the whole are not asked for
  await renderApp('/org/example/licences');
  const row = async (name: RegExp) => within(await screen.findByRole('row', { name }));
  const dust = await row(/Dust sensors/);
  expect(dust.getByText('An owner', { selector: 'td > span' })).toBeInTheDocument();
  expect(dust.getByText('not public, opened for Example')).toBeInTheDocument();
  expect(dust.getByText('2 places in the municipality')).toBeInTheDocument();
  expect(dust.getByText('1 place in the neighbours')).toBeInTheDocument();
  expect(dust.getByText('1 more')).toBeInTheDocument();
  expect(dust.getByRole('link', { name: 'terms' })).toHaveAttribute('href', 'https://example.org/cc');
  const roads = await row(/Roads/);
  expect(roads.getByText('1,234 objects on the map')).toBeInTheDocument();
  expect(roads.getByText('not stated')).toBeInTheDocument();
  expect(screen.getByRole('heading', { level: 1, name: 'Data and licences' })).toBeVisible();
});

test('the pages are those of its modules, in its order, and one unknown here is passed over', () => {
  expect(pagesOf(ANSWER.modules).map((p) => p.path)).toEqual(['', 'alerts', 'events', 'dashboards', 'dashboards/:slug', 'forecasts', 'entities/:id', 'series/:id', 'events/:id', 'licences', 'account']);
});

test('the warnings of the municipality, those of a neighbour under its name when it is added, and the past ones', async () => {
  const past = { ...alert(9, 'High water long ago', 14.1), state: 'closed', closed_at: NOW };
  const calls = stubApi({
    ...TABLE,
    'GET /api/v1/alerts': {
      body: (r: Request) => {
        const q = new URL(r.url).searchParams;
        const open = [alert(3, 'High water here', 14.1), ...(q.getAll('municipality').includes('2') ? [alert(2, 'High water beside', 14.3)] : [])];
        return { ...empty, items: q.get('state') === 'closed' ? [past] : open };
      },
    },
  });
  await renderApp('/org/example/alerts');
  const now = await screen.findByRole('region', { name: 'Our warnings now' });
  expect(await within(now).findByText(/High water here/)).toBeVisible();
  expect(within(now).queryByText(/High water beside/)).toBeNull();
  expect(await within(screen.getByRole('region', { name: 'Past warnings' })).findByText(/High water long ago/)).toBeVisible();
  expect(screen.getByRole('region', { name: 'Official warnings of ARSO' })).toHaveTextContent('No official warnings.');
  await userEvent.click(screen.getByRole('checkbox', { name: 'With the neighbouring municipalities' }));
  const added = await screen.findByRole('region', { name: 'Our warnings now' });
  expect(await within(added).findByRole('heading', { level: 3, name: 'Next' })).toBeVisible();
  expect(within(added).getByText(/High water beside/)).toBeVisible();
  // never without saying where: a member sees some of it in this area only
  const asked = calls.map((c) => new URL(c.url)).filter((u) => u.pathname === '/api/v1/alerts');
  expect(asked.every((u) => u.searchParams.has('municipality'))).toBe(true);
});

test('the forecasts: the own gauge first, a neighbour with its name, and whether high water is expected', async () => {
  const said = (series_id: number, place: string, lon: number, highest: number) => ({ series_id, place, lon, lat: 46.1, quantity: 'discharge', unit: 'm3/s', name: 'River discharge', measured: 10, measured_at: NOW, highest, highest_at: NOW, last: 20, last_at: NOW, accuracy: null });
  const rule = (n: number, value: number) => ({ rule: `high_water_${n}`, value, unit: 'm3/s', label: `level ${n}`, level: 'warning', class: 'hazard', alerts: true, basis: 'ARSO', compared: 'each value' });
  const rules = { body: { items: [rule(1, 100), rule(2, 200)] } };
  const calls = stubApi({
    ...TABLE,
    'GET /api/v1/forecasts': { body: { items: [{ id: 'rivers', title: 'Rivers', n_series: 2, model: 'm', state: 'ok', reason: null, last: NOW, step_s: 3600, horizon_s: 259200, every_s: 21600, skill: [], errors: [] }] } },
    'GET /api/v1/forecasts/rivers/series': { body: { group: 'rivers', model: 'm', issue_time: NOW, attribution: [], items: [said(20, 'A gauge beside', 14.3, 90), said(21, 'Gauge here', 14.1, 150)] } },
    'GET /api/v1/forecasts/rivers/curves': { body: { group: 'rivers', start: NOW, step_s: 10800, items: [] } },
    'GET /api/v1/series/20/rules': rules,
    'GET /api/v1/series/21/rules': rules,
  }); // prettier-ignore
  await renderApp('/org/example/forecasts');
  await userEvent.click(await screen.findByRole('checkbox', { name: 'With the neighbouring municipalities' }));
  await screen.findByText(/first high-water level \(100/, { selector: '[data-level]' });
  const rows = screen.getAllByRole('row').slice(1);
  expect(rows[0]).toHaveTextContent(/Gauge here.*above ARSO's first high-water level \(100 m³\/s\)/);
  expect(rows[1]).toHaveTextContent(/A gauge beside · Next.*below ARSO's first high-water level/);
  expect(calls.some((c) => new URL(c.url).pathname === '/api/v1/forecasts/rivers/series' && new URL(c.url).searchParams.get('lang') === 'en')).toBe(true);
});

test('the forecasts: the sensor of the municipality first and apart from the gauges', async () => {
  const said = (series_id: number, place: string, local: boolean) => ({ series_id, place, local, lon: 14.1, lat: 46.1, quantity: 'water_temperature', unit: 'Cel', name: 'Water temperature', measured: 5, measured_at: NOW, highest: 6, highest_at: NOW, last: 6, last_at: NOW, accuracy: null });
  stubApi({
    ...TABLE,
    'GET /api/v1/forecasts': { body: { items: [{ id: 'water_temperature', title: 'Water', n_series: 2, model: 'm', state: 'ok', reason: null, last: NOW, step_s: 86400, horizon_s: 345600, every_s: 86400, skill: [], errors: [] }] } },
    'GET /api/v1/forecasts/water_temperature/series': { body: { group: 'water_temperature', model: 'm', issue_time: NOW, attribution: [], items: [said(30, 'A gauge', false), said(31, 'Our sensor', true)] } },
    'GET /api/v1/forecasts/water_temperature/curves': { body: { group: 'water_temperature', start: NOW, step_s: 10800, items: [] } },
  }); // prettier-ignore
  await renderApp('/org/example/forecasts');
  await screen.findByRole('heading', { level: 2, name: 'At the gauges and stations of the state' });
  const [own, others] = (await screen.findAllByRole('table')) as [HTMLElement, HTMLElement];
  expect(own.closest('section[aria-label="The municipality\'s own sensors"]')).not.toBeNull();
  expect(own).toHaveTextContent('Our sensor');
  expect(own).not.toHaveTextContent('A gauge');
  expect(others).toHaveTextContent('A gauge');
  expect(others).not.toHaveTextContent('Our sensor');
});

test('what lies in the municipality comes before what lies in a neighbour', () => {
  const [own, next] = [{ entity_id: 1, name: 'Own', geometry: square(14, 46) }, { entity_id: 2, name: 'Next', geometry: square(14.2, 46) }];
  const org = { municipality: own, neighbours: [next] } as unknown as Org;
  expect(areaAt(org, { lon: 14.3, lat: 46.1 })).toBe(next);
  expect(areaAt(org, { lon: null, lat: 46.1 })).toBeNull();
  const at = [{ lon: 14.3, lat: 46.1 }, { lon: 15, lat: 46.1 }, { lon: 14.1, lat: 46.1 }];
  expect(nearby(org, at).map((x) => x.item)).toEqual([at[2], at[0]]);
});
