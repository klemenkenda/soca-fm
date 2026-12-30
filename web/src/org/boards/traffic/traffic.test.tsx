// Traffic and bicycles: what the sentence says, what "usual" stands on, and what is out of order. All values are invented.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';

import i18n from '../../../i18n';
import { stubApi } from '../../../test/app';
import { OrgContext, type Org } from '../../context';
import { sharedTime, spanOf } from '../hours';
import { lineOf } from './Course';
import { busyOf, freeBikes, slowestOf, type Counter, type Direction, type RoadsBikes, type Station } from './data';
import { Traffic } from './Traffic';
import { useNow } from './useNow';

const TS = '2026-12-30T09:00:00Z';
const flat = (n: number) => Array.from({ length: 24 }, () => n);
const way = (name: string, vehicles: number, speed: number | null, more: Partial<Direction> = {}): Direction => ({
  name, series_id: 80, now: { ts: TS, speed, usual_speed: speed === null ? null : 60 }, hour: { ts: TS, vehicles, usual: 200, days: 7 },
  today: [10, 20, 30], usual: { work: { days: 7, means: flat(200) }, off: { days: 5, means: flat(90) } }, ...more,
}); // prettier-ignore
const counter = (entity_id: number, name: string, directions: Direction[], own = true): Counter => ({ entity_id, name, lon: 14, lat: 46, own, road: 'R1', directions });
const station = (entity_id: number, name: string, value: number | null, own = true): Station => ({ entity_id, name, lon: 14, lat: 46, own, docks: 10, values: { bikes_available: { series_id: 90, ts: TS, value, unit: '1' }, docks_free: { series_id: 91, ts: TS, value: 6, unit: '1' } } });
const DATA: RoadsBikes = {
  at: TS, area: 'own', day: 'work', attribution: [], weather: [],
  counters: [counter(1, 'Bridge', [way('north', 260, 30), way('south', 220, 58)]), counter(2, 'Far', [way('east', 900, 5)], false)],
  bikes: [station(3, 'Square', 3), station(4, 'Broken', null), station(5, 'Beside', 8, false)],
}; // prettier-ignore

const ORG: Org = { slug: 'example', name: 'Example', emblem: null, municipality: { entity_id: 9, name: 'Example', geometry: { type: 'Polygon', coordinates: [] } }, neighbours: [], ids: [9], box: [14, 46, 14.2, 46.2], around: [14, 46, 14.2, 46.2], modules: [], dashboards: [], boards: [] };
const Sentence = () => {
  const now = useNow();
  return <p data-tone={now.tone}>{now.state === 'ok' ? now.text : now.state}</p>;
};
const show = (what: React.ReactNode, data: RoadsBikes) => {
  stubApi({ 'GET /api/v1/org/example/boards/traffic': { body: data }, 'GET /api/v1/events': { body: { items: [], next: null, attribution: [] } } });
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <OrgContext value={ORG}>{what}</OrgContext>
      </MemoryRouter>
    </QueryClientProvider>,
  );
};
vi.mock('../PlacesMap', () => ({ PlacesMap: ({ dots, label }: { dots: unknown[]; label: string }) => <div role="img" aria-label={`${label}: ${dots.length}`} /> }));
beforeEach(() => i18n.changeLanguage('en'));

test('only the municipality itself counts for the sentence', () => {
  expect(slowestOf(DATA)).toMatchObject({ counter: { name: 'Bridge' }, direction: { name: 'north' } });
  expect(busyOf(DATA)).toEqual({ ts: TS, more: 20 }); // 480 vehicles for 400
  expect(freeBikes(DATA)).toBe(3);
  expect(busyOf({ ...DATA, counters: [] })).toBeNull();
  expect(freeBikes({ ...DATA, bikes: [station(4, 'Broken', null)] })).toBeNull(); // not known is not none
});

test('a time is said once for those who share it', () => {
  const [a, b] = [TS, '2026-12-30T22:00:00Z'];
  expect(sharedTime([b, a, a])).toBe(a);
  expect(sharedTime([a, b])).toBe(b);
  expect(sharedTime([])).toBeNull();
  expect(spanOf(b)).toBe('23–24 h');
});

test('a line is broken where an hour is missing', () => {
  expect(lineOf([0, 50, null, 100], 100)).toBe('M5 100.0L15 50.0M35 0.0');
});

test('the sentence says where it is slow, how many vehicles and how many bicycles', async () => {
  show(<Sentence />, DATA);
  const said = await screen.findByText(/Traffic is slow at Bridge, direction north: 30 km\/h, where 60 km\/h is usual/);
  expect(said).toHaveAttribute('data-tone', 'warning');
  expect(said).toHaveTextContent('Between 10:00 and 11:00 the counters saw 20 % more vehicles than usual');
  expect(said).toHaveTextContent('3 bicycles are free');
});

test.each([
  ['free roads', { ...DATA, counters: [counter(1, 'Bridge', [way('north', 205, 58)])] }, /^No counter in the municipality shows slow traffic now\. .* about as many/],
  ['silent counters', { ...DATA, bikes: [], counters: [counter(1, 'Bridge', [way('north', 0, null, { now: null, hour: null })])] }, /^The road counters have sent nothing new/],
  ['nothing', { ...DATA, counters: [], bikes: [] }, /^none$/],
])('the sentence with %s', async (_, data, says) => {
  show(<Sentence />, data);
  expect(await screen.findByText(says)).toBeVisible();
});

test('the page: usual values with their days, a station out of order, no roadworks', async () => {
  show(<Traffic />, DATA);
  const roads = await screen.findByRole('region', { name: 'On the roads now' });
  expect(within(roads).getByText('260 vehicles')).toBeVisible();
  expect(within(roads).getAllByText('usually 200 (7 days)')).toHaveLength(3);
  expect(within(roads).getAllByText(/slower than usual/)).toHaveLength(2);
  expect(within(roads).getByText('The last whole hour, 10–11 h')).toBeVisible(); // once, and in no row
  expect(screen.getByRole('region', { name: 'Bicycles for hire' }).textContent?.match(/2026/g)).toHaveLength(1);
  const day = screen.getByRole('region', { name: 'The course of a day' });
  expect(within(day).getAllByText('Workday (7 days)')).toHaveLength(2);
  expect(within(day).getAllByText('1–2 h: Workday 200, Day off 90, Today 20')).toHaveLength(2);
  expect(day).toHaveTextContent('will still change');
  await userEvent.click(within(day).getByRole('button', { name: 'Far' }));
  expect(within(day).getAllByText('Workday (7 days)')).toHaveLength(1);
  expect(screen.getByRole('region', { name: 'Bicycles for hire' })).toHaveTextContent('out of order');
  expect(await screen.findByText('No roadworks are announced or under way here.')).toBeVisible();
  expect(screen.queryByRole('region', { name: 'Weather on the roads' })).toBeNull();
});

test('of many counters the slowest are a list, all are on a map, and one is chosen from a list', async () => {
  const many = Array.from({ length: 14 }, (_, i) => counter(100 + i, `Counter ${i}`, [way('north', 200, i === 9 ? 20 : i === 0 ? null : 60 - i)]));
  show(<Traffic />, { ...DATA, counters: many });
  const roads = await screen.findByRole('region', { name: 'On the roads now' });
  const names = within(roads).getAllByRole('link').map((l) => l.textContent).filter((x) => x?.startsWith('Counter'));
  expect(names).toEqual([9, 13, 12, 11, 10, 8, 7, 6].map((i) => `Counter ${i}`));
  expect(roads).toHaveTextContent('The 8 slowest of 14 counters');
  expect(within(roads).getByRole('img', { name: 'Map of the road counters: 14' })).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Counter' }), 'Counter 3');
  expect(screen.getByRole('combobox', { name: 'Counter' })).toHaveValue('103');
});
