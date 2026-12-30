// The dashboard about the water of a river. All values are invented.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';

import i18n from '../../../i18n';
import { stubApi } from '../../../test/app';
import { OrgContext, type Org } from '../../context';
import { scaleOf } from './Courses';
import { kmBetween, placesOf, usualDay } from './data';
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

test('a usual day goes by the hours of Slovenia, and names how many days it is made of', () => {
  // 11 UTC is noon in winter
  const day = usualDay(['2026-12-10T11:00:00Z', '2026-12-11T11:00:00Z', '2026-12-11T12:00:00Z', '2026-12-12T11:00:00Z'], [4, 6, 9, null]);
  expect(day.hours[12]).toEqual({ mean: 5, low: 4, high: 6 });
  expect(day.hours[13]).toEqual({ mean: 9, low: 9, high: 9 });
  expect(day.hours[11]).toBeNull();
  expect(day.days).toBe(2);
});

test('a scale is never so narrow that noise looks like an event', () => {
  expect(scaleOf([7, 7, null])).toEqual([6.75, 7.25]);
  expect(scaleOf([0, 100])).toEqual([-8, 108]);
  expect(scaleOf([null])).toEqual([0, 1]);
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
