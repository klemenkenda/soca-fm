// The rivers' dashboard: how the gauges stand to each other, what counts as a high water, and what the sentence says.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';

import i18n from '../../../i18n';
import { stubApi } from '../../../test/app';
import { OrgContext, type Org } from '../../context';
import { totalSince } from './Around';
import { apartOf, highWaters, ownOf, peakAhead, reached, reachesOf, shareOf, trendOf, type Pair } from './data';
import { Floods } from './Floods';
import { Past } from './Past';
import { Apart, Scheme } from './Scheme';
import { useNow } from './useNow';
import { namesOf, pathOf, Waves } from './Waves';

vi.mock('../../../components/map/Leaflet', async (actual) => ({ ...(await actual<object>()), LeafletMap: () => null }));

const HOUR = 3_600_000;
const NOW = Date.now();
const iso = (hours: number) => new Date(NOW + hours * HOUR).toISOString();
const gauge = (entity_id: number, name: string, flow = 10, ts = iso(-0.5)) => ({
  entity_id, name, newest: [{ quantity: 'discharge' as const, series_id: entity_id * 10, value: flow, unit: 'm3/s', ts, live: true }, { quantity: 'water_level' as const, series_id: entity_id * 10 + 1, value: 110, unit: 'cm', ts, live: true }],
}); // prettier-ignore
type G = ReturnType<typeof gauge>;
const pair = (from_gauge: G, to_gauge: G, more: Partial<Pair> = {}): Pair => ({ from_gauge, to_gauge, waves: 12, lower_first: 1, hours: { median: 3.5, low: 2, high: 4 }, below_hours: null, spans: [], ...more });
const [A, B, C, D, E] = [gauge(1, 'Upper left'), gauge(2, 'Lower left'), gauge(3, 'Upper right'), gauge(4, 'Lower right'), gauge(5, 'Lowest', 12.8)];
const PAIRS = [pair(A, B), pair(B, E, { hours: null, below_hours: 1 }), pair(C, D), pair(D, E, { hours: null, below_hours: 1 })];
const RULES = [320, 489, 557].map((value, i) => ({ rule: `high_water_${i + 1}`, class: 'hazard' as const, level: i === 2 ? ('alarm' as const) : ('warning' as const), alerts: true, value, unit: 'm3/s', label: `level ${i + 1}`, compared: 'a reading', basis: 'ARSO' }));
const chart = (values: number[], ahead: number[] = []) =>
  ({
    data: { ts: values.map((_, i) => iso(i - values.length + 0.5)), value: values, attribution: [] },
    rules: RULES,
    forecast: ahead.length ? { issue_time: iso(-2), values: ahead.map((v, i) => ({ ts: iso(i + 1), p10: v / 2, p50: v, p90: v * 1.5 })) } : null,
  }) as unknown as Parameters<typeof peakAhead>[0];

const ORG: Org = { slug: 'example', name: 'Example', emblem: null, municipality: { entity_id: 9, name: 'Example', geometry: { type: 'Polygon', coordinates: [] } }, neighbours: [], ids: [9], box: [14, 46, 14.2, 46.2], around: [14, 46, 14.2, 46.2], modules: [], dashboards: [], boards: [] };
const show = (what: React.ReactNode, org: Org = ORG) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <OrgContext value={org}>{what}</OrgContext>
      </MemoryRouter>
    </QueryClientProvider>,
  );
beforeEach(() => i18n.changeLanguage('en'));

test('two rivers and the one below their confluence', () => {
  const reaches = reachesOf(PAIRS);
  expect(reaches.map((r) => r.gauges.map((g) => g.name))).toEqual([['Upper left', 'Lower left'], ['Upper right', 'Lower right'], ['Lowest']]);
  expect(reaches.map((r) => r.on?.to_gauge.name ?? null)).toEqual(['Lowest', 'Lowest', null]);
  expect(reachesOf([pair(A, B)]).map((r) => r.gauges.length)).toEqual([2]);
  expect(reachesOf([])).toEqual([]);
});

test('levels, trend, highest forecast and the time that the running total covers', () => {
  expect([10, 320, 500, 900].map((v) => reached(v, RULES))).toEqual([0, 1, 2, 3]);
  expect(reached(900, [])).toBeNull(); // not known is not "below"
  expect(trendOf([iso(-4), iso(-3), iso(0)], [10, 10, 14])).toBe('rising');
  expect(trendOf([iso(-4), iso(-3), iso(0)], [10, 10, 10.5])).toBe('steady');
  expect(trendOf([iso(-30), iso(0)], [10, 5])).toBeNull(); // nothing to compare with
  expect(peakAhead(chart([10], [12, 40, 30, 25, 20, 15]), NOW)).toMatchObject({ value: 40, high: 60, ends: false });
  expect(peakAhead(chart([10], [12, 30, 40]), NOW)).toMatchObject({ value: 40, ends: true });
  expect(peakAhead(chart([10]), NOW)).toBeNull();
  expect(totalSince('2026-12-30T18:00:00Z')).toBe('2026-12-30T06:00:00.000Z');
  expect(totalSince('2026-12-30T19:00:00Z')).toBe('2026-12-30T18:00:00.000Z');
  expect(totalSince('2026-12-30T05:30:00Z')).toBe('2026-12-29T18:00:00.000Z');
});

test('days next to a higher one are the same high water', () => {
  const values: (number | null)[] = Array.from({ length: 60 }, () => 5);
  [values[10], values[11], values[12], values[40], values[41]] = [80, 100, 90, 70, null];
  expect(highWaters('2020-01-01', values, 2).map((h) => [h.day.slice(0, 10), h.value])).toEqual([['2020-01-12', 100], ['2020-02-10', 70]]);
});

test('a curve is not drawn over a gap', () => {
  expect(pathOf([{ t: 0, x: 0, y: 1 }, { t: HOUR, x: 1, y: 2 }, { t: 9 * HOUR, x: 9, y: 3 }])).toBe('M0.0 1.0L1.0 2.0M9.0 3.0');
});

test('the scheme says the flow, the state and the usual time, and gives an old reading its age', () => {
  const old = gauge(1, 'Upper left', 10, iso(-30));
  const flows = new Map([[5, chart([5, 5, 5, 5, 12.8], [20, 113])]]);
  show(<Scheme reaches={reachesOf([pair(old, B), ...PAIRS.slice(1)])} places={new Map([[5, { river: 'The river', lon: null, lat: null, days: null }]])} flows={flows} now={NOW} />);
  const lowest = screen.getByRole('region', { name: 'The river' });
  expect(within(lowest).getByRole('link', { name: '12.8 m³/s' })).toHaveAttribute('href', '/series/50');
  expect(lowest).toHaveTextContent('rising');
  expect(lowest).toHaveTextContent("below ARSO's high-water levels");
  expect(lowest).toHaveTextContent('Forecast: about 113 m³/s, at most some 170 m³/s');
  expect(screen.getAllByText('usually 3.5 h')).toHaveLength(2);
  expect(screen.getAllByText('less than 1 hour')).toHaveLength(2);
  expect(screen.getByText(/30 hours ago/)).toBeVisible();
});

test('the waves stand from the upper gauge to the lowest, and tell the flow of the chosen time', async () => {
  const flows = new Map([[1, chart([4, 9, 5, 4], [6, 7])], [5, chart([10, 10, 25, 12], [15, 20])]]);
  show(<Waves reaches={reachesOf(PAIRS)} flows={flows} now={NOW} />);
  expect(screen.getAllByRole('img').map((x) => x.getAttribute('aria-label'))).toEqual([expect.stringContaining('Upper left'), expect.stringContaining('Lowest')]);
  expect(screen.getAllByText('first high-water level 320 m³/s')).toHaveLength(2); // far above the curves: named, not drawn
  expect(screen.getByRole('button', { name: 'Now' })).toBeDisabled();
  expect(screen.getByRole('slider')).toBeVisible();
});

test('levels too close for a name each share one', () => {
  expect(namesOf([60, 45, 10].map((y) => ({ y }))).map((g) => g.map((l) => l.y))).toEqual([[10], [45, 60]]);
  expect(namesOf([48, 29, 10].map((y) => ({ y }))).map((g) => g.map((l) => l.y))).toEqual([[10, 29], [48]]); // measured from the name, not from the line before
  const near = (values: number[]) => ({ ...chart([300, 310]), rules: RULES.map((r, i) => ({ ...r, value: values[i]! })) });
  const flows = new Map([[1, near([320, 340, 360])], [5, near([100, 200, 340])]]);
  show(<Waves reaches={reachesOf(PAIRS)} flows={flows} now={NOW} />);
  expect(screen.getByText('first, second, and third high-water level')).toBeVisible();
  for (const name of ['level 1', 'level 2', 'level 3']) expect(screen.getByText(name)).toBeVisible(); // far enough apart: as ARSO's rule names them
});

test('past high waters name the period and that they are means of days', async () => {
  stubApi({ 'GET /api/v1/series/days': { body: { first: '1953-01-01', series: [{ key: 'k', series_id: 1, entity_id: 5, unit: 'm3/s', values: [10, 423.3, 20] }], attribution: [] } } });
  show(<Past gauges={[E]} places={new Map([[5, { river: null, lon: null, lat: null, days: 'k' }]])} />);
  expect(await screen.findByText('423 m³/s')).toBeVisible();
  expect(screen.getByText(/Means of whole days, from 1 Jan 1953 to 3 Jan 1953/)).toBeVisible();
  await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Gauge:' }), 'Lowest');
});

function Sentence() {
  const now = useNow();
  return <p data-tone={now.tone}>{now.state === 'ok' ? now.text : now.state}</p>;
}
const table = (lowest: G, highest: number | null) => ({
  'GET /api/v1/rivers/travel-times': { body: { step_minutes: 30, reckoned_at: null, items: [pair(A, B), pair(B, lowest)], attribution: [] } },
  'GET /api/v1/series/20/rules': { body: { series_id: 20, items: RULES } },
  'GET /api/v1/series/50/rules': { body: { series_id: 50, items: RULES } },
  'GET /api/v1/forecasts/rivers/series': { body: { group: 'rivers', model: 'm', issue_time: iso(-2), attribution: [], items: highest === null ? [] : [{ series_id: 50, highest, highest_at: iso(40), last: highest, last_at: iso(highest === 113 ? 41 : 70) }] } },
});

test.each([
  [E, null, 'ok', /^No high water: .* Lowest is the nearest to it, with 12\.8 m³\/s\.$/],
  [E, 113, 'ok', /^No high water: .* expects a rise at Lowest, to about 113 m³\/s .*\. The forecast ends there; the river may rise on\.$/],
  [E, 400, 'warning', /above ARSO's first high-water level\.$/],
  [gauge(5, 'Lowest', 500), null, 'warning', /^High water: Lowest has 500 m³\/s, above ARSO's second/],
  [gauge(5, 'Lowest', 600), null, 'critical', /third and highest/],
])('the sentence: %#', async (lowest, highest, tone, words) => {
  stubApi(table(lowest, highest));
  show(<Sentence />);
  const said = await screen.findByText(words);
  expect(said).toHaveAttribute('data-tone', tone);
});

const there = (g: G, river: string) => ({ ...g, river });
const travel = (gauges: object[], items: object[] = []) => ({ body: { step_minutes: 30, reckoned_at: null, items, gauges, attribution: [] } });
const rules = (series_id: number, items = RULES) => ({ body: { series_id, items } });

test('gauges without a pair are of the municipality too, each once', () => {
  const here = [there(gauge(8, 'Alone'), 'Brook'), there(B, 'Left'), there(E, 'Main')];
  expect(ownOf(PAIRS, here).map((g) => g.name)).toEqual(['Lower left', 'Lowest', 'Lower right', 'Alone']);
  expect(apartOf(PAIRS, here).map((g) => g.name)).toEqual(['Alone']);
  expect([shareOf(80, RULES), shareOf(80, [])]).toEqual([0.25, null]);
});

test.each([
  ['the nearest by its share, not by its flow', [gauge(6, 'Big', 200), gauge(7, 'Brook', 24)], {}, /^No high water: .* Brook is the nearest to it, with 24 m³\/s\.$/],
  ['one without levels', [gauge(6, 'Big', 200), gauge(7, 'Brook', 20)], { 70: [] }, /^No high water where ARSO has .* Big is the nearest to it, with 200 m³\/s\. For some/],
  ['none with levels', [gauge(7, 'Brook', 20)], { 70: [] }, /^Brook now has 20 m³\/s\. ARSO has no high-water level/],
  ['two above', [gauge(6, 'Big', 330), gauge(7, 'Brook', 60)], {}, /^High water: Brook has 60 m³\/s, above ARSO's third.* Also above a high-water level: Big\.$/],
  ['only heights', [{ ...gauge(6, 'Big'), newest: gauge(6, 'Big').newest.slice(1) }], {}, /^Only the height of the water is measured here/],
])('the sentence of gauges that stand alone: %s', async (_, gauges, more, says) => {
  const small = RULES.map((r) => ({ ...r, value: r.value / 10 }));
  const of: Record<number, typeof RULES> = { 60: RULES, 70: small, ...more };
  stubApi({
    'GET /api/v1/rivers/travel-times': travel(gauges.map((g) => there(g as G, 'River'))),
    'GET /api/v1/series/60/rules': rules(60, of[60]),
    'GET /api/v1/series/70/rules': rules(70, of[70]),
    'GET /api/v1/forecasts/rivers/series': { body: { group: 'rivers', model: 'm', issue_time: iso(-2), attribution: [], items: [] } },
  });
  show(<Sentence />);
  expect(await screen.findByText(says)).toBeVisible();
});

test('the page without any pair: each gauge under its river, the neighbours apart and their curves on request', async () => {
  const [own, next] = [gauge(6, 'Big', 200), gauge(7, 'Brook', 40)];
  const place = (g: G) => ({ body: { entity_id: g.entity_id, name: g.name, type: 'monitoring_station', lon: 14, lat: 46, attrs: {}, relations: [], series: [], attribution: [] } });
  stubApi({
    'GET /api/v1/rivers/travel-times': { body: (request: Request) => (new URL(request.url).searchParams.get('municipality') === '9' ? travel([there(own, 'Great river')]) : travel([there(next, 'Small river')])).body },
    'GET /api/v1/rivers/now': { body: { items: [{ series_id: 70, marks: [32, 48], ts: iso(0), value: 40, before_ts: null, before_value: null }], attribution: [] } },
    'GET /api/v1/series/60/chart': { body: chart([200, 200, 200]) },
    'GET /api/v1/series/70/chart': { body: chart([40, 40, 40]) },
    'GET /api/v1/entities/6': place(own),
    'GET /api/v1/latest': { body: { items: [], attribution: [] } },
    'GET /api/v1/forecasts/groundwater/series': { body: { group: 'groundwater', model: 'm', issue_time: null, attribution: [], items: [] } },
    'GET /api/v1/map/base': { body: { municipalities: [] } },
    'GET /api/v1/exposure': {
      body: (request: Request) => {
        const valid = new URL(request.url).searchParams.get('scenario') === 'valid';
        return { items: valid ? [{ municipality_id: 9, municipality: 'x', n: 440, n_all: 1000 }] : [{ subject: 'building', category: 'residential', n: 50, n_all: 1000, people: 100 }], attribution: [] };
      },
    },
  }); // prettier-ignore
  show(<Floods />, { ...ORG, neighbours: [{ entity_id: 8, name: 'Beside', geometry: { type: 'Polygon', coordinates: [] } }], ids: [9, 8] });
  const now = await screen.findByRole('region', { name: 'The rivers now' });
  expect(within(now).getByRole('heading', { name: 'Great river' })).toBeVisible();
  expect(now).toHaveTextContent('is not known');
  const beside = await screen.findByRole('region', { name: 'Gauges in the neighbouring municipalities' });
  expect(within(beside).getByRole('heading', { name: 'Small river' })).toBeVisible();
  expect(await within(beside).findByText('above the first high-water level')).toBeVisible(); // from the answer for all, without its curve
  expect(within(beside).queryByRole('img')).toBeNull();
  await userEvent.click(within(beside).getByRole('button', { name: 'Show their last seven days and the forecast' }));
  expect(await within(beside).findByRole('img', { name: /Brook/ })).toBeInTheDocument();
  expect(await screen.findByText(/covers 44 % of the buildings here/)).toBeVisible();
});

test('a gauge with a level only tells it with its age and the marks of its owner', () => {
  const level = (ts: string, value: number) => ({ entity_id: 8, name: 'Small', river: 'Brook', newest: [{ quantity: 'water_level' as const, series_id: 81, value, unit: 'cm', ts, live: true, marks: [{ name: 'raised', value: 40 }] }] });
  const { unmount } = show(<Apart gauges={[level(iso(-16), 55)]} flows={new Map()} now={NOW} />);
  expect(screen.getByRole('link', { name: 'level 55 cm' })).toHaveAttribute('href', '/series/81');
  expect(screen.getByText('"raised" from 40 cm, as marked by the municipality')).toBeVisible(); // too old to say that it is above
  expect(screen.getByText(/16 hours ago/)).toBeVisible();
  expect(screen.queryByText('no flow measured')).toBeNull();
  unmount();
  show(<Apart gauges={[level(iso(-1), 55)]} flows={new Map()} now={NOW} />);
  expect(screen.getByText('above "raised" (40 cm, as marked by the municipality)')).toBeVisible();
});

const handed = (entity_id: number, name: string) => ({ entity_id, name, river: 'Brook', newest: [{ quantity: 'water_level' as const, series_id: entity_id * 10, value: 55, unit: 'cm', ts: iso(-1), live: false, marks: [{ name: 'raised', value: 40 }] }] });

test('levels from files tell their time and are never high now; gauges of one river have one heading', () => {
  show(<Apart gauges={[handed(1, 'Mill'), there(gauge(3, 'Alone'), 'River'), handed(2, 'Bridge')]} flows={new Map()} now={NOW} />);
  expect(screen.getAllByRole('heading').map((h) => h.textContent)).toEqual(['Brook', 'River']);
  const brook = screen.getByRole('heading', { name: 'Brook' }).closest('li')!;
  expect(brook).toHaveTextContent(/Mill.*Bridge/);
  expect(within(brook).getAllByText(/20\d\d.*, from a file, not live$/)).toHaveLength(2); // one hour old, and still with its date
  expect(within(brook).getAllByText('"raised" from 40 cm, as marked by the municipality')).toHaveLength(2);
  expect(brook.querySelector('[data-level]')).toBeNull();
});

test.each([
  ['only files', [handed(8, 'Mill')], /^The water levels here come from files, not live/],
  ['files beside a gauge that is silent', [handed(8, 'Mill'), there(gauge(6, 'Big', 200, iso(-9)), 'River')], /^The gauges have sent nothing/],
])('the sentence takes no level of a file for the height of now: %s', async (_, gauges, says) => {
  stubApi({ 'GET /api/v1/rivers/travel-times': travel(gauges), 'GET /api/v1/series/60/rules': rules(60), 'GET /api/v1/forecasts/rivers/series': { body: { group: 'rivers', model: 'm', issue_time: null, attribution: [], items: [] } } });
  show(<Sentence />);
  expect(await screen.findByText(says)).toBeVisible();
});

test('without gauges in the municipality there is nothing to show', async () => {
  stubApi({ 'GET /api/v1/rivers/travel-times': { body: { step_minutes: 30, reckoned_at: null, items: [], attribution: [] } } });
  show(<Sentence />);
  expect(await screen.findByText('none')).toBeVisible();
});
