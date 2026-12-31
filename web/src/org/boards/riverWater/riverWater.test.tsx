// The dashboard about the water of a river. All values are invented.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';

import i18n from '../../../i18n';
import { stubApi } from '../../../test/app';
import { OrgContext, type Org } from '../../context';
import { Courses, scaleOf } from './Courses';
import { daysAhead, type Entity, type Forecast, highestAhead, isWhole, kmBetween, placesOf, silences, usualDay, type Values } from './data';
import { Ahead } from './Ahead';
import { useNow } from './useNow';

const NOW = Date.now();
const ago = (hours: number) => new Date(NOW - hours * 3_600_000).toISOString();
const item = (entity_id: number, hours: number) => ({ entity_id, name: `Place ${entity_id}`, type: 'monitoring_station', lon: 14, lat: 46, series_id: entity_id * 10, unit: 'mg/L', official: false, ts: ago(hours), value: 9, alert_level: null, age_s: hours * 3600 });
type Items = Parameters<typeof placesOf>[0];

const ORG: Org = { slug: 'example', name: 'Example', emblem: null, municipality: { entity_id: 9, name: 'Example', geometry: { type: 'Polygon', coordinates: [] } }, neighbours: [], ids: [9], box: [14, 46, 14.2, 46.2], around: [14, 46, 14.2, 46.2], modules: [], dashboards: [], boards: [] };
beforeEach(() => i18n.changeLanguage('en'));

test('sensors are told from samples of the past', () => {
  const found = placesOf([item(1, 9000), item(2, 0.2), item(3, 12000)] as Items, NOW);
  expect(found.probe?.entity_id).toBe(2);
  expect(found.samples.map((x) => x.entity_id)).toEqual([1, 3]);
  expect(placesOf([item(1, 9000)] as Items, NOW).probe).toBeNull();
});

test('a usual day goes by the hours of Slovenia and is made of whole days only', () => {
  // a day of Slovenia in winter begins at 23 UTC of the day before; 18 hours of it are enough, 17 are not
  const from = (start: string, hours: number) => Array.from({ length: hours }, (_, i) => new Date(Date.parse(start) + i * 3_600_000).toISOString());
  const parts = [from('2026-12-09T23:00:00Z', 24), from('2026-12-10T23:00:00Z', 18), from('2026-12-11T23:00:00Z', 17)];
  const day = usualDay(parts.flat(), parts.flatMap((p, i) => p.map(() => [4, 6, 100][i]!)));
  expect(day.days).toBe(2);
  expect(day.hours[12]).toEqual({ mean: 5, low: 4, high: 6 });
  expect(day.hours[18]).toEqual({ mean: 4, low: 4, high: 4 });
  // a day without the value of one hour is not whole by its times alone
  expect(usualDay(parts[1]!, parts[1]!.map((_, i) => (i === 0 ? null : 1))).days).toBe(0);
});

test('the silence of the sensors is told from the data: only when all are silent, and until now where it goes on', () => {
  const at = (h: number) => new Date(Date.UTC(2026, 11, 1, h)).toISOString();
  const of = (hours: number[], value = hours.map((): number | null => 1)) => ({ ts: hours.map(at), value }) as Values;
  const now = Date.UTC(2026, 11, 3);
  const spans = silences([of([0, 1, 20, 21]), of([0, 1, 5, 21], [1, 1, null, 1])], now).map((x) => [x.from, x.to]);
  expect(spans).toEqual([[Date.parse(at(2)), Date.parse(at(20))], [Date.parse(at(22)), now]]);
  expect(silences([of([0, 1, 20]), of([5, 9, 14])], Date.parse(at(22)))).toEqual([]);
  expect(silences([], now)).toEqual([]);
});

test('whole numbers are told by the lowest and highest of the hours', () => {
  expect(isWhole({ min: [10, 10], max: [11, null] })).toBe(true);
  expect(isWhole({ min: [10, 10.2], max: [11, 11] })).toBe(false);
  expect(isWhole({ min: null, max: null })).toBe(false);
});

test('a scale is never so narrow that noise looks like an event', () => {
  expect(scaleOf([7, 7, null])).toEqual([6.75, 7.25]);
  expect(scaleOf([0, 100])).toEqual([-8, 108]);
  expect(scaleOf([null])).toEqual([0, 1]);
  expect(scaleOf([0, 100], 0.5, 0)).toEqual([0, 108]);
  expect(scaleOf([10, 20], 0.5, 0)[0]).toBeCloseTo(9.2);
});

test('kilometres', () => {
  expect(kmBetween({ lon: 14, lat: 46 }, { lon: 14, lat: 46.1 })).toBeCloseTo(11.06, 1);
  expect(kmBetween({ lon: 14, lat: 46 }, { lon: 14.1, lat: 46 })).toBeCloseTo(7.73, 1);
});

function Sentence() {
  const now = useNow();
  return <p data-tone={now.tone ?? 'none'}>{now.state === 'ok' ? now.text : now.state}</p>;
}
const say = (items: object[], hours = 0.2) => {
  const series = (quantity: string, value: number, unit: string, n: number) => ({ series_id: n, quantity, unit, latest: { ts: ago(hours), value } });
  stubApi({
    'GET /api/v1/latest': { body: { quantity: 'water_oxygen', items, truncated: false, attribution: [] } },
    'GET /api/v1/entities/2': { body: { entity_id: 2, name: 'A river, the bridge', attrs: {}, attribution: [], relations: [], series: [series('water_temperature', 5.04, 'Cel', 21), series('water_oxygen', 11, 'mg/L', 22), series('water_oxygen_saturation', 91, '%', 23)] } },
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <OrgContext value={ORG}>
          <Sentence />
        </OrgContext>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}; // prettier-ignore

test('the sentence says how the water is, without a judgement', async () => {
  say([item(2, 0.2), item(1, 9000)]);
  const said = await screen.findByText(/^A river, the bridge: the water has 5 °C, 11 mg\/L of oxygen, 91 ?% of what water this warm can hold\.$/);
  expect(said).toHaveAttribute('data-tone', 'none');
});

test('sensors that are silent are named, and without any there is no dashboard', async () => {
  say([item(2, 20)], 20);
  expect(await screen.findByText('A river, the bridge: the sensors have sent nothing for more than three hours.')).toHaveAttribute('data-tone', 'warning');
});

test('samples of the past alone make no dashboard', async () => {
  say([item(1, 9000)]);
  expect(await screen.findByText('none')).toBeVisible();
});

const DAY = 86_400_000;
/** The end of the day of UTC that many days after today: that is how a mean of a day is stamped. */
const dayEnd = (n: number, from: number) => new Date((Math.floor(from / DAY) + 1 + n) * DAY).toISOString();
const forecast = (from: number, beside: object | null = null) =>
  ({
    series_id: 21, group: 'water_temperature', model: 'water_temp', models: [], reference: 'persistence', left_out: null, evaluation: [],
    forecast: { issue_time: new Date(from).toISOString(), version: '1', kind: 'statistical', step: '1 days 00:00:00', beside, values: [-1, 0, 1, 2].map((n) => ({ ts: dayEnd(n, from), p10: 4 + n, p50: 5 + n, p90: 6 + n })) },
  }) as unknown as Forecast; // prettier-ignore

test('the days ahead begin with today, each at its middle', () => {
  const noon = Date.UTC(2026, 11, 10, 11);
  const days = daysAhead(forecast(noon), noon);
  expect(days.map((d) => [d.at, d.today, d.p50])).toEqual([[Date.UTC(2026, 11, 10, 12), true, 5], [Date.UTC(2026, 11, 11, 12), false, 6], [Date.UTC(2026, 11, 12, 12), false, 7]]);
  expect(daysAhead(undefined, noon)).toEqual([]);
  const hourly = { forecast: { step: '0 days 01:00:00', values: [[1, 5], [2, 9], [80, 50]].map(([h, p50]) => ({ ts: new Date(noon + h! * 3_600_000).toISOString(), p50 })) } } as unknown as Forecast;
  expect(daysAhead(hourly, noon)).toEqual([]);
  expect(highestAhead(hourly, noon)?.value).toBe(9); // what comes after three days is left out
});

const place = (entity_id: number, name: string, series: object[]) => ({ entity_id, name, attrs: {}, attribution: [], relations: [], series }) as unknown as Entity;
const measured = (series_id: number, quantity: string, value: number, unit: string) => ({ series_id, quantity, unit, latest: { ts: ago(0.2), value } });
const showAhead = (beside: object, gauge?: Entity) => {
  stubApi({
    'GET /api/v1/series/21/forecast': { body: forecast(NOW, beside) },
    'GET /api/v1/series/31/forecast': { body: { forecast: { step: '0 days 01:00:00', values: [{ ts: ago(-5), p50: 12 }, { ts: ago(-9), p50: 20 }] } } },
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <Ahead entity={place(2, 'A river, the bridge', [measured(21, 'water_temperature', 5, 'Cel')])} beside={gauge} now={NOW} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}; // prettier-ignore

test('the next days of the own sensor, what they are made from, and the gauge below as context', async () => {
  showAhead({ gauge: 'The mill', filled_hours: 30, hours: 48 }, place(3, 'The mill', [measured(31, 'discharge', 10, 'm3/s')]));
  const card = await screen.findByRole('region', { name: 'The next days' });
  expect(await screen.findByText(/10 m³\/s, highest in the next three days 20 m³\/s/)).toBeVisible();
  expect(card).toHaveTextContent("Water temperature: A river, the bridge the municipality's own sensor");
  expect(card).toHaveTextContent('between 5 °C and 7 °C');
  expect(card).toHaveTextContent('Of the 48 hours before it the sensor did not send 30; they come from the gauge beside it (The mill)');
});

test('a sensor without holes starts from itself alone, and one that was silent from the gauge', async () => {
  showAhead({ gauge: null, filled_hours: 0, hours: 48 });
  expect(await screen.findByText(/and starts from the sensor's own measurements\.$/)).toBeVisible();
  cleanup();
  showAhead({ gauge: null, filled_hours: 48, hours: 48 });
  expect(await screen.findByText(/starts from the gauge beside the sensor \(not public\)/)).toBeVisible();
});

test('the curve of the temperature goes on dashed as far as the forecast, and the others end now', () => {
  const now = Date.UTC(2026, 11, 10, 11);
  const data = { ts: [now - 2 * 3_600_000, now - 3_600_000].map((x) => new Date(x).toISOString()), value: [5, 5] } as unknown as Values;
  const course = { digits: 1, unit: 'Cel', data };
  const { container } = render(<Courses now={now} days={14} courses={[{ key: 'a', title: 'Warm', ahead: daysAhead(forecast(now), now), ...course }, { key: 'b', title: 'Other', ...course }]} />);
  const [warm, other] = [...container.querySelectorAll('figure')];
  expect(warm!.querySelectorAll('path[class*="coming"]')).toHaveLength(1);
  expect(other!.querySelectorAll('path[class*="coming"]')).toHaveLength(0);
  fireEvent.change(screen.getByRole('slider'), { target: { value: String(now + 30 * 3_600_000) } });
  expect(warm).toHaveTextContent('6 °Cforecast, mean of the day');
  expect(other).toHaveTextContent('Other–');
});
