// Safety and outages: what goes on, what is counted together, and what is left out. Places and numbers are invented.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';

import i18n from '../../../i18n';
import { stubApi } from '../../../test/app';
import { OrgContext, type Org } from '../../context';
import { meanOf, once, watchedAs, yearsOf, type Safety } from './data';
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
const show = (what: React.ReactNode, data: Safety, now: object[] = [], coming: object[] = []) => {
  stubApi({
    'GET /api/v1/org/example/boards/safety': { body: data },
    'GET /api/v1/events?phase=now': page(now),
    'GET /api/v1/events?phase=coming': page(coming),
    'GET /api/v1/events?phase=over': page([]),
    'GET /api/v1/events/types': { body: { items: [] } },
    'GET /api/v1/map/base': { body: { municipalities: [] } },
  });
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <OrgContext value={ORG}>{what}</OrgContext>
      </MemoryRouter>
    </QueryClientProvider>,
  );
};
beforeEach(() => i18n.changeLanguage('en'));

test('kinds together or one, and the mean of whole years only', () => {
  const calls = DATA.interventions!;
  expect(yearsOf(calls, 9, 'all')).toEqual([11, 21, 5]);
  expect(yearsOf(calls, 9, 'fire')).toEqual([10, 20, 5]);
  expect(meanOf(calls, [11, 21, 5])).toBe(16);
  expect(meanOf({ ...calls, rate_years: null }, [11, 21, 5])).toBeNull();
  expect(['intervention_fire', 'power_cut_planned', 'warning_wind'].map(watchedAs)).toEqual(['calls', 'cuts', 'warnings']);
});

test('an incident of the report and of the live list stands once', () => {
  const at = (event_id: number, t_start: string, live: boolean, type = 'intervention_fire') => ({ ...event(event_id, type), t_start, attrs: live ? { live } : {} });
  const all = [at(1, '2026-12-28T10:00:00Z', false), at(2, '2026-12-28T10:00:00Z', true), at(3, '2026-12-28T23:30:00Z', false), at(4, '2026-12-28T23:30:00Z', true), at(5, '2026-12-30T08:00:00Z', true), at(6, '2026-12-28T10:00:00Z', false, 'power_cut_planned')];
  type Events = Parameters<typeof once>[0];
  // 23:30 UTC is already the 29th in Slovenia, the last day of the report
  expect(once(all as Events, '2026-12-29').map((e) => e.event_id)).toEqual([1, 4, 5, 6]);
  expect(once(all as Events, undefined)).toHaveLength(6);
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

test('the page: a year that is not over, the neighbours, accidents and earthquakes', async () => {
  show(<SafetyAndOutages />, DATA, [event(3, 'intervention_medical')]);
  const calls = await screen.findByRole('region', { name: 'Interventions by year' });
  expect(within(calls).getByText(/^2026, to .*: 5$/)).toBeInTheDocument();
  expect(calls).toHaveTextContent('All: 16 a year in 2024–2025');
  await userEvent.click(within(calls).getByRole('button', { name: 'Fires' }));
  expect(calls).toHaveTextContent('Fires: 15 a year in 2024–2025');
  expect(within(calls).queryByRole('button', { name: 'False alarms' })).toBeNull(); // there were none
  const singly = () => within(calls).queryByRole('link', { name: 'The single events of 2026' })?.getAttribute('href') ?? null;
  expect(singly()).toBe('/events?type=intervention_fire&from=2026-01-01&to=2026-12-29');
  await userEvent.click(within(calls).getByRole('button', { name: 'Other' }));
  expect(singly()).toBeNull(); // help to ill people is among them
  expect(within(screen.getByRole('region', { name: 'Beside the neighbours' })).getAllByRole('listitem')).toHaveLength(3);
  expect(screen.getByRole('region', { name: 'Road accidents' })).toHaveTextContent('In 2025 there were 40 accidents: 9 with injured people, 1 in which somebody died.');
  expect(await screen.findByText(/3 earthquakes with their epicentre here since 2005/)).toBeVisible();
  expect(await screen.findByText('Nothing is going on or announced.')).toBeVisible(); // the help to somebody ill is not listed
});
