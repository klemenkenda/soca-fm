// Air and noise: what the sentence says, what is left out when there is too little of it, and what is named official.
// Places and values are invented.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';

import i18n from '../../../i18n';
import { stubApi } from '../../../test/app';
import { OrgContext, type Org } from '../../context';
import { AirAndNoise } from './AirAndNoise';
import { having, highOzone, mostNo2, picturedOf, placesOf, verdict, worstOf, type AirNoise, type AirPlace, type Dust, type GasPlace, type Gases } from './data';
import { useNow } from './useNow';

const dust = (last_24h: number | null, more: Partial<Dust> = {}): Dust => ({
  series_id: 70, ts: '2026-12-30T09:00:00Z', value: 12, last_24h,
  days: Array.from({ length: 14 }, (_, i) => ({ day: `2026-12-${16 + i}`, value: i < 4 ? null : 10 + i })),
  by_hour: null, calm: null, inversion: null, first: null, last: null, weekdays: null, seasons: null, ...more,
}); // prettier-ignore
const place = (entity_id: number, name: string, more: Partial<AirPlace> = {}): AirPlace => ({ entity_id, name, lon: 14, lat: 46, own: true, official: false, pm10: null, pm2_5: null, wind: null, ...more });
const STATE = place(3, 'State', { own: false, official: true, pm2_5: dust(9, { first: '2022-01-01', last: '2026-12-29', weekdays: [11, 12, 13, 14, 15, 9, 8], seasons: [{ days: 900, mean: 21 }, { days: 700, mean: 7 }] }) });
const DATA: AirNoise = {
  at: '2026-12-30T10:00:00Z', area: 'own', inversion_now: true, heights: [400, 800], attribution: [], official: STATE,
  limits: { pm10: [{ who: 'eu', value: 50, from_year: null }, { who: 'who', value: 45, from_year: null }], pm2_5: [{ who: 'eu', value: 25, from_year: 2030 }, { who: 'who', value: 15, from_year: null }] },
  places: [
    place(1, 'Square', { pm2_5: dust(24, { calm: { hours: 60, hours_else: 90, mean: 30, mean_else: 15 }, by_hour: { days: 9, means: Array.from({ length: 24 }, (_, h) => (h === 19 ? 33 : 10)) } }), pm10: dust(30) }),
    place(2, 'School', { pm2_5: dust(null) }),
  ],
  noise: [{ entity_id: 1, name: 'Square', lon: 14, lat: 46, own: true, all_day: [{ day: '2026-12-28', value: 58 }, { day: '2026-12-29', value: 61 }], night: [{ day: '2026-12-29', value: 47 }] }],
}; // prettier-ignore

const ORG: Org = { slug: 'example', name: 'Example', emblem: null, municipality: { entity_id: 9, name: 'Example', geometry: { type: 'Polygon', coordinates: [] } }, neighbours: [], ids: [9], box: [14, 46, 14.2, 46.2], around: [14, 46, 14.2, 46.2], modules: [], dashboards: [], boards: [] };
const Sentence = () => {
  const now = useNow();
  return <p data-tone={now.tone}>{now.state === 'ok' ? now.text : now.state}</p>;
};
const show = (what: React.ReactNode, data: AirNoise) => {
  stubApi({ 'GET /api/v1/org/example/boards/air-noise': { body: data } });
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <OrgContext value={ORG}>{what}</OrgContext>
      </MemoryRouter>
    </QueryClientProvider>,
  );
};
beforeEach(() => i18n.changeLanguage('en'));

test('the worst place is the one furthest above its own limit, and the official station stands once', () => {
  expect(worstOf(DATA)).toMatchObject({ quantity: 'pm2_5', value: 24, place: { name: 'Square' } }); // 30 of PM10 is less of 45
  expect(worstOf({ ...DATA, places: [STATE] })).toBeNull(); // a neighbour's says nothing about here
  expect(placesOf(DATA).map((p) => p.name)).toEqual(['Square', 'School', 'State']);
  expect(placesOf({ ...DATA, places: [...DATA.places, STATE] })).toHaveLength(3);
  const c = { hours: 30, hours_else: 30, mean_else: 10 };
  expect([20, 11, 7].map((mean) => verdict({ ...c, mean }))).toEqual(['more', 'same', 'less']);
});

test('the sentence says more dust, its likely cause and that it is a sensor', async () => {
  show(<Sentence />, DATA);
  const said = await screen.findByText(/More dust than WHO recommends: Square had 24 µg\/m³ of PM2.5/);
  expect(said).toHaveAttribute('data-tone', 'warning');
  expect(said).toHaveTextContent('a likely cause');
  expect(said).toHaveTextContent('not an official measurement');
});

test.each([
  ['little dust', { ...DATA, places: [place(1, 'Square', { pm2_5: dust(6) })] }, /^Little dust/],
  ['too few values', { ...DATA, places: [place(2, 'School', { pm2_5: dust(null) })] }, /^Too few values/],
  ['noise alone', { ...DATA, places: [] }, /The last night at Square had 47 dB\(A\)/],
  ['nothing', { ...DATA, places: [], noise: [] }, /^none$/],
])('the sentence with %s', async (_, data, says) => {
  show(<Sentence />, data);
  expect(await screen.findByText(says)).toBeVisible();
});

test('the page: every place with what it is, and weekdays of the official station alone', async () => {
  show(<AirAndNoise />, DATA);
  const today = await screen.findByRole('region', { name: 'Dust over the last 24 hours' });
  expect(within(today).getByText('24 µg/m³')).toBeVisible();
  expect(within(today).getByText('too few values')).toBeVisible();
  expect(within(today).getByText('The last hour is 10–11 h')).toBeVisible();
  expect(today).not.toHaveTextContent('2026');
  expect(within(today).getByText('official station, in a neighbouring municipality')).toBeVisible();
  expect(within(today).getByText('EU, limit for a day from 2030: 25 µg/m³')).toBeVisible();
  expect(screen.getByRole('region', { name: 'At what time of day' })).toHaveTextContent('from 9 days, most at 19–20 h');
  expect(screen.getByText('2 times as much dust', { exact: false })).toBeVisible();
  const years = screen.getByRole('region', { name: 'Weekdays and the heating season' });
  expect(years).toHaveTextContent('From the official station State only');
  expect(years).toHaveTextContent('900 days');
  expect(screen.getByRole('region', { name: 'Noise' })).toHaveTextContent('58 dB(A) to 61 dB(A) in 2 days');
});

test('of many places three have pictures, and the reader chooses one of them', async () => {
  const many = [5, 9, null, 30, 12].map((v, i) => place(10 + i, `Place ${i}`, { pm2_5: dust(v) }));
  const beside = place(20, 'Next door', { own: false, pm2_5: dust(90) });
  const found = [...many, beside, STATE].map((p) => ({ place: p, dust: p.pm2_5! }));
  const names = (picked: number | null, of = found) => picturedOf(of, picked).shown.map((f) => f.place.name);
  expect(names(null)).toEqual(['Place 3', 'Place 4', 'State']);
  expect(names(20)).toEqual(['Place 3', 'Next door', 'State']);
  expect(names(13)).toEqual(['Place 3', 'Place 4', 'State']); // it is there already
  expect(names(null, found.slice(0, 4))).toHaveLength(4); // few enough for all
  expect(names(null, found.slice(0, 5))).toEqual(['Place 3', 'Place 4']); // no official station
  expect(having(found.slice(0, 2), found, (f) => f.dust.seasons).map((f) => f.place.name)).toEqual(['State']);

  show(<AirAndNoise />, { ...DATA, places: [...many, beside] });
  const days = await screen.findByRole('region', { name: 'The last 14 days' });
  expect(within(screen.getByRole('region', { name: 'Dust over the last 24 hours' })).getAllByRole('listitem')).toHaveLength(7);
  expect(screen.getByText(/show 3 of 7 places/)).toBeVisible();
  expect(within(days).getAllByRole('figure')).toHaveLength(3);
  await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Place to show as well:' }), 'Place 2');
  expect(within(days).getByRole('link', { name: 'Place 2' })).toBeInTheDocument();
  expect(within(days).queryByRole('link', { name: 'Place 4' })).toBeNull();
  expect(screen.getByRole('region', { name: 'Weekdays and the heating season' })).toHaveTextContent('From the official station State only');
});

const flat = (v: number) => ({ days: 8, means: Array.from({ length: 24 }, () => v) });
const gasAt = (entity_id: number, name: string, last_24h: number | null, more: Partial<GasPlace> = {}): GasPlace => ({ entity_id, name, lon: 14, lat: 46, series_id: 90 + entity_id, own: true, official: true, closed: false, ts: '2026-12-30T09:00:00Z', value: 31, last_24h, highest_8h: 20, by_hour: { work: null, off: null }, year_mean: null, ...more });
const GASES: Gases = {
  year: 2025, ozone_season: false,
  limits: {
    no2: [{ who: 'who', over: 'day', value: 25, times: null, from_year: null }, { who: 'eu', over: 'hour', value: 200, times: 18, from_year: null }, { who: 'eu', over: 'year', value: 40, times: null, from_year: null }, { who: 'eu', over: 'day', value: 50, times: 18, from_year: 2030 }, { who: 'eu', over: 'year', value: 20, times: null, from_year: 2030 }],
    o3: [{ who: 'eu', over: 'eight_hours', value: 120, times: 25, from_year: null }, { who: 'eu', over: 'hour', value: 180, times: null, from_year: null }],
  },
  no2: [gasAt(4, 'Crossroads', 28, { by_hour: { work: flat(40), off: flat(15) }, year_mean: 22 }), gasAt(5, 'Mill', 12, { official: false, closed: true })],
  o3: [gasAt(4, 'Crossroads', null, { highest_8h: 131 })],
}; // prettier-ignore

test('gases: the values beside their limits, workdays beside days off, and what is not public', async () => {
  show(<AirAndNoise />, { ...DATA, gases: GASES });
  const gases = await screen.findByRole('region', { name: 'Gases' });
  expect(within(gases).getByText('28 µg/m³ in 24 hours')).toBeVisible();
  expect(gases).toHaveTextContent('mean of 2025: 22 µg/m³');
  expect(gases).toHaveTextContent('EU limits in force: 200 µg/m³ in an hour, which may be exceeded in 18 hours a year, and 40 µg/m³ as the mean of a year.');
  expect(within(gases).getByText('not a station of the state network, not public')).toBeVisible();
  expect(within(gases).getByText('7–8 h: workday 40 µg/m³, day off 15 µg/m³')).toBeInTheDocument();
  expect(gases).toHaveTextContent('Ozone is measured here too (Crossroads)');
  expect(gases).not.toHaveTextContent('131');
});

test('ozone in the warm half of the year, and no section without a station', async () => {
  const { unmount } = show(<AirAndNoise />, { ...DATA, gases: { ...GASES, ozone_season: true } });
  expect(await screen.findByText('highest mean of eight hours in the last 24: 131 µg/m³')).toBeVisible();
  unmount();
  show(<AirAndNoise />, DATA);
  expect(await screen.findByRole('region', { name: 'Noise' })).toBeVisible();
  expect(screen.queryByRole('region', { name: 'Gases' })).toBeNull();
});

test('the sentence tells of a gas above its value, and of little of it only where there is no dust', async () => {
  expect(mostNo2(GASES)).toMatchObject({ value: 28, limit: 25 });
  expect(mostNo2({ ...GASES, no2: [gasAt(6, 'Beyond', 90, { own: false })] })).toBeNull();
  expect(highOzone(GASES)).toBeNull(); // not its season
  expect(highOzone({ ...GASES, ozone_season: true })).toMatchObject({ value: 131, over: 'eight_hours' });
  const { unmount } = show(<Sentence />, { ...DATA, places: [place(1, 'Square', { pm2_5: dust(6) })], gases: GASES });
  const said = await screen.findByText(/^Little dust.*Nitrogen dioxide is above WHO's value/);
  expect(said).toHaveAttribute('data-tone', 'warning');
  unmount();
  show(<Sentence />, { ...DATA, places: [], noise: [], gases: { ...GASES, no2: [gasAt(5, 'Mill', 12)] } });
  expect(await screen.findByText(/^Nitrogen dioxide is below WHO's value for a day, 25 µg\/m³/)).toHaveAttribute('data-tone', 'ok');
});

test('the other dust has its own places and limits', async () => {
  show(<AirAndNoise />, DATA);
  await userEvent.click(await screen.findByRole('button', { name: 'PM10, all dust that is inhaled' }));
  const today = screen.getByRole('region', { name: 'Dust over the last 24 hours' });
  expect(within(today).getAllByRole('listitem')).toHaveLength(1);
  expect(within(today).getByText('EU, limit for a day: 50 µg/m³')).toBeVisible();
  expect(screen.queryByRole('region', { name: 'Weekdays and the heating season' })).toBeNull();
});
