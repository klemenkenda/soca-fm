// Safety and outages: what goes on, what is counted together, and what is left out. Places and numbers are invented.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Navigate, Route, Routes } from 'react-router';

import i18n from '../../../i18n';
import { stubApi } from '../../../test/app';
import { OrgContext, type Org } from '../../context';
import { gapOf } from '../../useCutsGap';
import en from '../../../i18n/locales/org/en.json';
import { BoardPage } from '../BoardPage';
import { inOne, outlierOf, usualOf, watchedAs, yearsOf, type Safety } from './data';
import { SafetyAndOutages } from './SafetyAndOutages';
import { useNow } from './useNow';

const kinds = (fire: number[], other: number[]) => ({ fire, other });
const DATA: Safety = {
  at: '2026-12-30T10:00:00Z', area: 'around', attribution: [], since: { power_cuts: '2026-12-22T21:00:00Z', meteoalarm: '2026-12-21T14:00:00Z' },
  towns: [{ entity_id: 9, name: 'Example', own: true, people: 2000 }, { entity_id: 8, name: 'Beside', own: false, people: 1000 }],
  interventions: {
    years: [2024, 2025, 2026], until: '2026-12-29', rate_years: [2024, 2025],
    towns: [{ entity_id: 9, kinds: kinds([10, 20, 5], [1, 1, 0]), rate: 8 }, { entity_id: 8, kinds: kinds([3, 3, 3], [0, 0, 0]), rate: 3 }],
    months: [{ month: '2026-10-01', n: 4, usual: 6 }, { month: '2026-11-01', n: 12, usual: 7 }],
  },
  accidents: { years: [2025, 2026], until: '2026-06-30', rate_years: [2025, 2025], towns: [{ entity_id: 9, all: [40, 18], injured: [9, 4], dead: [1, 0], rate: 20 }] },
  earthquakes: { count: 3, first: '2005-08-30T00:00:00Z', strongest: [{ event_id: 5, ts: '2010-01-15T12:00:00Z', magnitude: 2.4 }] },
}; // prettier-ignore
const event = (event_id: number, type: string) => ({ event_id, type, source: 'x', t_start: '2026-12-30T08:00:00Z', t_end: null, lon: null, lat: null, entity_id: 9, severity: null, magnitude: null, attrs: {}, geom_quality: 'unknown' });

const ORG: Org = { slug: 'example', name: 'Example', emblem: null, municipality: { entity_id: 9, name: 'Example', geometry: { type: 'Polygon', coordinates: [] } }, neighbours: [], ids: [9], box: [14, 46, 14.2, 46.2], around: [14, 46, 14.2, 46.2], modules: [], dashboards: [], boards: [] };
const Sentence = () => {
  const now = useNow();
  return <p data-tone={now.tone}>{now.state === 'ok' ? now.text : now.state}</p>;
};
const page = (items: object[]) => ({ body: { items, next: null, attribution: [] } });
const show = (what: React.ReactNode, data: Safety, now: object[] = [], coming: object[] = [], over: object[] = [], org: Org = ORG) => {
  stubApi({
    'GET /api/v1/org/example/boards/safety': { body: data },
    'GET /api/v1/events?phase=now': page(now),
    'GET /api/v1/events?phase=coming': page(coming),
    'GET /api/v1/events?phase=over': page(over),
    'GET /api/v1/events/types': { body: { items: [] } },
    'GET /api/v1/map/base': { body: { municipalities: [] } },
  });
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <OrgContext value={org}>{what}</OrgContext>
      </MemoryRouter>
    </QueryClientProvider>,
  );
};
i18n.addResourceBundle('en', 'translation', { org: en }, true, false); // comes with the portal
beforeEach(() => i18n.changeLanguage('en'));

test('kinds together or one, and the usual of whole years only', () => {
  const calls = DATA.interventions!;
  expect(yearsOf(calls, 9, 'all')).toEqual([11, 21, 5]);
  expect(yearsOf(calls, 9, 'fire')).toEqual([10, 20, 5]);
  expect(usualOf(calls, [11, 21, 5])).toBe(16);
  expect(usualOf({ ...calls, rate_years: null }, [11, 21, 5])).toBeNull();
  const five = { ...calls, years: [2020, 2021, 2022, 2023, 2024, 2025, 2026], rate_years: [2021, 2025] };
  expect(usualOf(five, [900, 20, 22, 130, 18, 19, 900])).toBe(20); // one storm does not lift it
  expect(outlierOf(five, [900, 20, 22, 130, 18, 19, 900])).toEqual({ year: 2023, n: 130 });
  expect(outlierOf(five, [0, 20, 22, 39, 18, 19, 0])).toBeNull();
  expect(outlierOf(five, [0, 1, 1, 4, 1, 1, 0])).toBeNull(); // a handful is chance
  expect(['intervention_fire', 'power_cut_planned', 'warning_wind'].map(watchedAs)).toEqual(['calls', 'cuts', 'warnings']);
});

test('successive warnings for one hazard and region are one', () => {
  const warned = (event_id: number, from: string, to: string, severity: number, area = 'A', type = 'warning_flood') => ({ ...event(event_id, type), t_start: `2026-12-${from}:00Z`, t_end: `2026-12-${to}:00Z`, severity, attrs: { area } });
  type Events = Parameters<typeof inOne>[0];
  const now = [warned(1, '30T05:00', '30T11:00', 1), warned(2, '30T05:00', '30T11:00', 1, 'B'), { ...event(3, 'power_cut_planned'), t_end: '2026-12-30T11:00:00Z' }];
  const coming = [warned(4, '30T11:00', '30T23:00', 2), warned(5, '31T10:00', '31T12:00', 1), warned(6, '30T11:00', '30T12:00', 1, 'A', 'warning_wind')];
  const made = inOne(now as unknown as Events, coming as unknown as Events);
  expect(made.now.map((e) => [e.event_id, e.t_end, e.severity])).toEqual([[1, '2026-12-30T23:00:00Z', 2], [2, '2026-12-30T11:00:00Z', 1], [3, '2026-12-30T11:00:00Z', null]]);
  expect(made.coming.map((e) => e.event_id)).toEqual([6, 5]); // a pause of hours is an end
});

test('of what is over a few lines and a link, and the sources once at the end', async () => {
  const past = Array.from({ length: 12 }, (_, i) => ({ ...event(100 + i, 'intervention_fire'), t_end: '2026-12-30T09:00:00Z' }));
  show(<SafetyAndOutages />, DATA, [], [], past);
  const link = await screen.findByRole('link', { name: 'Of the last 30 days: 12. All of them, and earlier ones' });
  expect(link.getAttribute('href')).toMatch(/^\/events\?type=intervention&type=traffic_accident&type=reported_accident&type=power_cut&from=\d{4}-\d\d-\d\d$/);
  expect(within(link.closest('div')!).getAllByRole('listitem')).toHaveLength(8);
  expect(screen.getByRole('heading', { name: 'The newest interventions, accidents and power cuts' })).toBeInTheDocument();
});

test('the sentence counts what goes on, but never help to ill people', async () => {
  show(<Sentence />, DATA, [event(1, 'warning_wind'), { ...event(2, 'intervention_fire'), attrs: { live: true } }, event(3, 'intervention_medical')], [event(4, 'power_cut_planned')]);
  const said = await screen.findByText(/^1 official warning is in force\. 1 intervention began in the last hours\. 1 more is announced\./);
  expect(said).toHaveAttribute('data-tone', 'warning');
  expect(said).toHaveTextContent('In November 2026 there were 12 interventions, usually 7.');
});

test.each([
  ['all rights and nothing going on', DATA, /^No official warning, intervention or power cut that we know of/],
  ['no right to the interventions', { ...DATA, interventions: null, since: { meteoalarm: '2026-12-21T14:00:00Z' } }, /^No official warning is in force now\.$/],
  ['nothing at all', { ...DATA, interventions: null, accidents: null, earthquakes: null }, /^none$/],
])('the sentence with %s', async (_, data, says) => {
  show(<Sentence />, data);
  expect(await screen.findByText(says)).toBeVisible();
});

test('where the cuts of a company are not here, nothing says that there are none', async () => {
  const of = (company: string, covered: boolean, part: number[] = []) => ({ company: `Elektro ${company}`, municipalities: [9], part, covered });
  const { unmount } = show(<Sentence />, DATA, [], [], [], { ...ORG, distributors: [of('Example', false)] });
  expect(await screen.findByText(/^No official warning or intervention that we know of is going on now\. We do not have the power cuts of Elektro Example here\./)).toBeVisible();
  unmount();
  const two = [of('Example', false, [9]), of('Other', true, [9])];
  show(<Sentence />, DATA, [], [], [], { ...ORG, distributors: two });
  expect(await screen.findByText(/intervention or power cut that we know of is going on now\. We do not have the power cuts of Elektro Example, which supplies a part/)).toBeVisible();
  expect([gapOf(two, [9]).whole, gapOf(two, [8]).missing, gapOf(null, [9]).whole]).toEqual([false, [], false]);
});

test('the sources of the sentence and of the page stand once, after both', async () => {
  const credit = { source: 'x', title: 'X', publisher: null, licence: 'CC BY 4.0', licence_url: null, attribution: 'Example Office' };
  const pages = (
    <Routes>
      <Route path="/" element={<Navigate to="/safety" />} />
      <Route path="/:slug" element={<BoardPage />} />
    </Routes>
  );
  show(pages, { ...DATA, attribution: [credit] }, [], [], [], { ...ORG, boards: ['safety'] });
  const calls = await screen.findByRole('region', { name: 'Interventions by year' });
  const named = await screen.findAllByText(/Example Office/);
  expect(named).toHaveLength(1);
  expect(calls.compareDocumentPosition(named[0]!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

test('the page: a year that is not over, the neighbours, accidents and earthquakes', async () => {
  show(<SafetyAndOutages />, DATA, [event(3, 'intervention_medical')]);
  const calls = await screen.findByRole('region', { name: 'Interventions by year' });
  expect(within(calls).getByText(/^2026, to .*: 5$/)).toBeInTheDocument();
  expect(calls).toHaveTextContent('All: 16 in the usual year, the median of 2024–2025.');
  const columns = within(calls).getByRole('list');
  act(() => columns.focus());
  await userEvent.keyboard('{ArrowLeft}');
  expect(within(calls).getAllByText('2025: 21')).toHaveLength(2); // in the list, and said above it
  await userEvent.click(within(calls).getByRole('button', { name: 'Fires' }));
  expect(calls).toHaveTextContent('Fires: 15 in the usual year, the median of 2024–2025.');
  expect(within(calls).queryByRole('button', { name: 'False alarms' })).toBeNull(); // there were none
  const singly = () => within(calls).queryByRole('link', { name: 'The single events of 2026' })?.getAttribute('href') ?? null;
  expect(singly()).toBe('/events?type=intervention_fire&from=2026-01-01&to=2026-12-29');
  await userEvent.click(within(calls).getByRole('button', { name: 'Other' }));
  expect(singly()).toBeNull(); // help to ill people is among them
  expect(within(screen.getByRole('region', { name: 'Beside the neighbours' })).getAllByRole('listitem')).toHaveLength(3);
  expect(screen.getByRole('region', { name: 'Road accidents' })).toHaveTextContent('In 2025 there were 40 accidents: 9 with injured people, 1 in which somebody died.');
  expect(await screen.findByText(/3 earthquakes with their epicentre here since 2005/)).toBeVisible();
  expect(await screen.findByText('We know of nothing that is going on or announced.')).toBeVisible(); // the help to somebody ill is not listed
});
