// Getting around a city: what is full, what is empty, and that "usual" is said only when it is known. All values are invented.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';

import i18n from '../../../i18n';
import { stubApi } from '../../../test/app';
import { OrgContext, type Org } from '../../context';
import { CityTraffic } from './CityTraffic';
import { byFullness, isTight, sortOut, type City, type Park, type Station } from './data';
import { useNow } from './useNow';

vi.mock('../PlacesMap', () => ({ PlacesMap: ({ label }: { label: string }) => <div role="img" aria-label={label} /> }));

const TS = '2026-12-30T09:00:00Z';
const park = (entity_id: number, name: string, free: number | null, capacity: number | null, more: Partial<Park> = {}): Park => ({ entity_id, name, lon: 14, lat: 46, own: true, series_id: 70, ts: TS, free, capacity, since: '2026-12-22T10:00:00Z', usual: null, days: 0, ...more });
const value = (v: number | null) => ({ series_id: 90, ts: TS, value: v, unit: '1' });
const station = (entity_id: number, name: string, bikes: number | null, docks: number | null, own = true): Station => ({ entity_id, name, lon: 14, lat: 46, own, docks: 10, values: { bikes_available: value(bikes), docks_free: value(docks) } });
const DATA: City = {
  at: TS, area: 'own', day: 'work', attribution: [],
  parks: [park(1, 'Wide', 60, 80, { usual: 40, days: 12 }), park(2, 'Broken', null, 50), park(3, 'Tight', 4, 50), park(4, 'Full', 0, 30), park(5, 'Unknown size', 9, null)],
  bikes: [station(11, 'Square', 3, 4), station(12, 'Hill', 0, 10), station(13, 'Lake', 10, 0), station(14, 'Out', null, null), station(15, 'Beside', 0, 9, false)],
}; // prettier-ignore
const ORG: Org = { slug: 'example', name: 'Example', emblem: null, municipality: { entity_id: 9, name: 'Example', geometry: { type: 'Polygon', coordinates: [] } }, neighbours: [], ids: [9], box: [14, 46, 14.2, 46.2], around: [14, 46, 14.2, 46.2], modules: [], dashboards: [], boards: [] };

const Sentence = () => {
  const now = useNow();
  return <p>{now.state === 'ok' ? now.text : now.state}</p>;
};
const show = (what: React.ReactNode, data: City) => {
  stubApi({
    'GET /api/v1/org/example/boards/city-traffic': { body: data },
    'GET /api/v1/org/example/boards/traffic': { body: { at: TS, area: 'own', day: 'work', attribution: [], weather: [], counters: [], bikes: [] } },
    'GET /api/v1/events': { body: { items: [], next: null, attribution: [] } },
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

test('the fullest first, and what is not known is neither full nor empty', () => {
  expect(byFullness(DATA.parks).map((p) => p.name)).toEqual(['Full', 'Tight', 'Wide', 'Unknown size', 'Broken']);
  expect(DATA.parks.filter(isTight).map((p) => p.name)).toEqual(['Tight', 'Full']);
  const { empty, full, out, rest, known } = sortOut(DATA.bikes);
  expect([empty, full, out].map((list) => list.map((s) => s.name))).toEqual([['Hill', 'Beside'], ['Lake'], ['Out']]);
  expect([rest, known]).toEqual([1, 4]);
});

test('the sentence is about the municipality itself', async () => {
  show(<Sentence />, DATA);
  expect(await screen.findByText('Free parking spaces: 73 (car parks: 4). Full or nearly full: Full, Tight. Bicycle stations: 1 without a bicycle, 1 without a free dock, of 3.')).toBeVisible();
});

test('no sentence where there is neither', async () => {
  show(<Sentence />, { ...DATA, parks: [], bikes: [] });
  expect(await screen.findByText('none')).toBeVisible();
});

test('the page: the usual number with its days, and since when we count where it is not known', async () => {
  show(<CityTraffic />, DATA);
  const parks = await screen.findByRole('region', { name: 'Car parks' });
  expect(within(parks).getByText('usually 40 at this hour (12 days)')).toBeVisible();
  expect(within(parks).getAllByText(/^usually/)).toHaveLength(1);
  expect(parks).toHaveTextContent('after three weeks of counts. The counts here begin on 22 Dec 2026.');
  expect(within(parks).getByRole('img', { name: 'Wide: 75 % free' })).toBeInTheDocument();
  expect(within(parks).getAllByRole('img')).toHaveLength(3);
  const bikes = screen.getByRole('region', { name: 'Bicycle stations' });
  expect(within(bikes).getByRole('link', { name: 'Lake' })).toBeVisible();
  expect(within(bikes).queryByText('Square')).toBeNull();
  expect(bikes).toHaveTextContent('Out of order, or without a reliable count: 1.');
  expect(screen.getByRole('img', { name: 'Map: Car parks' })).toBeInTheDocument();
});
