// The water under a city: what is usual, for whom it is not known, and how a day is read. All values are invented.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';

import i18n from '../../../i18n';
import { stubApi } from '../../../test/app';
import { OrgContext, type Org } from '../../context';
import { CityWater } from './CityWater';
import { classOf, dayOfYear, pathOf, type CityWater as Water, type Well } from './data';
import { useNow } from './useNow';

vi.mock('../PlacesMap', () => ({ PlacesMap: ({ label, legend }: { label: string; legend: { words: string }[] }) => <div role="img" aria-label={`${label}: ${legend.map((l) => l.words).join(', ')}`} /> }));

const TS = '2026-12-30T05:00:00Z';
const LEVELS = [-500, -450, -400, -350, -300];
const usual = { years: 40, first: 1980, last: 2025, lower: 6, levels: LEVELS, course: Array.from({ length: 73 }, (_, i) => ({ day: 1 + 5 * i, levels: LEVELS.map((v) => v - i) })) };
const well = (entity_id: number, name: string, value: number, more: Partial<Well> = {}): Well => ({ entity_id, name, lon: 14, lat: 46, own: true, water: 'The plain', series_id: 70, ts: TS, value, days: [{ day: '2026-12-29', value: value - 1 }, { day: '2026-12-30', value }], surface_known: true, usual, ...more }); // prettier-ignore
const place = (entity_id: number, name: string, value: number) => ({ entity_id, name, lon: 14, lat: 46, own: true, water: null, series_id: 80, ts: TS, value, days: [{ day: '2026-12-28', value: 12 }, { day: '2026-12-29', value: 3 }] }); // prettier-ignore
const DATA: Water = {
  at: TS, area: 'own', attribution: [], rivers: [place(20, 'Bridge', 2.5)], rain: [place(21, 'Gauge of rain', 3)],
  wells: [well(1, 'Low', -470), well(2, 'Middle', -405), well(3, 'No height', -900, { surface_known: false, usual: null }), well(4, 'Young', -200, { usual: null }), well(5, 'Beside', -200, { own: false })],
}; // prettier-ignore
const ORG: Org = { slug: 'example', name: 'Example', emblem: null, municipality: { entity_id: 9, name: 'Example', geometry: { type: 'Polygon', coordinates: [] } }, neighbours: [], ids: [9], box: [14, 46, 14.2, 46.2], around: [14, 46, 14.2, 46.2], modules: [], dashboards: [], boards: [] };

const Sentence = () => {
  const now = useNow();
  return <p>{now.state === 'ok' ? now.text : now.state}</p>;
};
const show = (what: React.ReactNode, data: Water) => {
  stubApi({ 'GET /api/v1/org/example/boards/city-water': { body: data } });
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <OrgContext value={ORG}>{what}</OrgContext>
      </MemoryRouter>
    </QueryClientProvider>,
  );
};
beforeEach(() => i18n.changeLanguage('en'));

test('usual is the middle half of the years', () => {
  expect([-501, -500, -450, -350, -300, -299].map((v) => classOf(well(1, 'x', v)))).toEqual(['muchLower', 'lower', 'usual', 'usual', 'higher', 'muchHigher']);
  expect(classOf(well(1, 'x', -1, { usual: null }))).toBe('unknown');
});

test('a line breaks at a gap and at New Year', () => {
  expect([dayOfYear('2026-01-01'), dayOfYear('2026-12-31'), dayOfYear('2028-12-31')]).toEqual([1, 365, 365]);
  const at = (...days: number[]) => pathOf(days.map((x) => ({ x, y: 1 })), 2); // prettier-ignore
  expect(at(1, 2, 5, 6)).toBe('M1.0 1.0L2.0 1.0M5.0 1.0L6.0 1.0');
  expect(at(365, 1, 2)).toBe('M365.0 1.0M1.0 1.0L2.0 1.0');
});

test.each([
  ['the wells of the municipality with a usual level', DATA, 'Groundwater for this time of the year: lower than usual at 1 wells, usual at 1, higher than usual at 0.'],
  ['wells without one', { ...DATA, wells: DATA.wells.slice(2, 4) }, 'Groundwater is measured at 2 wells. What is usual there is not known.'],
  ['no wells', { ...DATA, wells: [] }, 'none'],
])('the sentence: %s', async (_, data, says) => {
  show(<Sentence />, data);
  expect(await screen.findByText(says)).toBeVisible();
});

test('the page: each well with its years, and why another has none', async () => {
  show(<CityWater />, DATA);
  const wells = await screen.findByRole('region', { name: 'The wells now' });
  expect(within(wells).getByText('4.70 m below the surface')).toBeVisible();
  expect(within(wells).getAllByText('It was lower than now in 6 of 40 years at this time.')).toHaveLength(3);
  expect(within(wells).getByText(/^The height of the surface at this well is not known/)).toBeVisible();
  expect(within(wells).getByText(/^The archive of this well is too short/)).toBeVisible();
  expect(within(wells).getByRole('img', { name: 'Map of the wells: lower than usual, usual, much higher than usual, usual level not known' })).toBeInTheDocument();
  expect(wells).toHaveTextContent('they say nothing about drinking water');
  const year = screen.getByRole('region', { name: 'Through the year' });
  expect(within(year).getAllByRole('option').map((o) => o.textContent)).toEqual(['Low', 'Middle', 'Beside']); // prettier-ignore
  expect(year).toHaveTextContent('30 Dec: usually 4.22 to 5.22 m below the surface, in the middle 4.72 m. This year 4.70 m.');
  fireEvent.change(within(year).getByRole('slider', { name: 'Day of the year' }), { target: { value: '1' } });
  expect(year).toHaveTextContent('1 Jan: usually 3.50 to 4.50 m below the surface, in the middle 4.00 m.');
  const feeds = screen.getByRole('region', { name: 'Rivers and rain, the last 30 days' });
  expect(within(feeds).getByRole('img', { name: 'Bridge: flow by days, from 3.0 to 12.0 m³/s' })).toBeInTheDocument();
  expect(within(feeds).getByRole('img', { name: 'Gauge of rain: rain by days, together 15 mm' })).toBeInTheDocument();
});
