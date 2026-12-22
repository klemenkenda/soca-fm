import { cleanup, fireEvent, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import calibration from '../../../../src/soca_fm/infra/assets/cerknica.json';
import { person, renderApp, stubApi } from '../../test/app';
import { gaps, sameDay, slotOf, yearsOn } from '../through/days';
import { choose, Lake, presets, usualYear, type History } from './data';
import { cast } from './floor';

const DAY = 86_400_000;
/** The lake from 1 January 2020 on: 300 cm, dry in the summer of 2021, a flood, a gap, and today, 22 December 2023. */
function history(more: Partial<History> = {}): History {
  const first = Date.UTC(2020, 0, 1);
  const levels = Array.from({ length: (Date.UTC(2023, 11, 22) - first) / DAY + 1 }, (_, i): number | null => {
    const d = new Date(first + i * DAY).toISOString().slice(0, 10);
    if (d >= '2023-01-01' && d < '2023-11-17') return null;
    if (d === '2022-11-29') return 654;
    return d >= '2021-07-01' && d < '2021-09-01' ? 40 : 300;
  });
  return {
    entity_id: 7, first: '2020-01-01', levels, ts: '2023-12-22T19:00:00Z', level_cm: 342, curve: calibration.curve as History['curve'],
    outline_from_cm: calibration.certain_from_cm, top_cm: calibration.top_cm, largest_m2: 17_170_000,
    images: { n: 54, first: '2018-04-21', last: '2026-12-12' }, forecast: null, attribution: [], ...more,
  };
}
const FORECAST: History['forecast'] = {
  issued_at: '2023-12-22T19:30:00Z', rain_from: null, rain_days: 1,
  days: [
    { day: '2023-12-23', level_cm: [330, 350, 380], area_m2: [10e6, 14.7e6, 17e6] },
    { day: '2023-12-24', level_cm: [300, 360, 500], area_m2: [null, null, null] },
  ],
  past: [{ year: 2020, level_cm: [340, 335] }],
};

test('the area is read from the curve by straight lines, and there is none above the highest level seen', () => {
  const lake = new Lake(history());
  const row = (level: number) => calibration.curve.find((r) => r[0] === level)!;
  expect(lake.areaAt(300)).toEqual({ area: row(300)[1]! / 100, low: row(300)[2]! / 100, high: row(300)[3]! / 100 });
  expect(lake.areaAt(245)!.area).toBeCloseTo((row(240)[1]! + row(250)[1]!) / 200, 6);
  expect(lake.areaAt(calibration.top_cm)).not.toBeNull();
  expect(lake.areaAt(calibration.top_cm + 1)).toBeNull();
  expect(lake.areaAt(null)).toBeNull();
});

test('today has the newest reading, a day ahead has its range, and a gap stays one', () => {
  const lake = new Lake(history({ forecast: FORECAST }));
  expect(lake.at(lake.today)).toMatchObject({ kind: 'today', level: 342 });
  expect(lake.end - lake.today).toBe(2);
  expect(lake.at(lake.today + 1)).toMatchObject({ kind: 'future', level: 350, between: [330, 380], area: { low: 10, area: 14.7, high: 17 } });
  expect(lake.at(lake.end).area).toBeNull(); // its upper end is above what was ever seen
  expect(lake.courses[0]).toMatchObject({ year: 2020, from: lake.today + 1 });
  const [[from, to]] = gaps(lake) as [[number, number]];
  expect([from, to].map((i) => lake.date(i).toISOString().slice(0, 10))).toEqual(['2023-01-01', '2023-11-16']);
  expect(lake.at(from)).toMatchObject({ level: null, area: null });
});

test('the jumps go to the highest water and the middle of the longest dry time', () => {
  const lake = new Lake(history());
  const { flood, dry, dryDays } = presets(lake);
  expect(lake.date(flood).toISOString().slice(0, 10)).toBe('2022-11-29');
  expect(dryDays).toBe(62);
  expect(lake.date(dry).toISOString().slice(0, 7)).toBe('2021-08');
});

test('the same date is found in other years, whatever the leap years, and only where there is a level', () => {
  const lake = new Lake(history());
  const day = lake.indexOf('2022-03-01');
  expect(sameDay(lake, day, 10).map((i) => lake.date(i).toISOString().slice(0, 10))).toEqual(['2021-03-01', '2020-03-01']);
  expect(lake.date(yearsOn(lake, day, -2)).toISOString().slice(0, 10)).toBe('2020-03-01');
  expect(yearsOn(lake, 5, -1)).toBe(0);
  expect(slotOf(new Date('2021-03-01'))).toBe(slotOf(new Date('2020-03-01')));
  expect(usualYear(lake)[slotOf(new Date('2020-08-01'))]).toBeNull(); // four years are too few to say what is usual
});

test('the floor is turned to the view: what lies east is on the right when one looks north', () => {
  const floods = new Float32Array(400).fill(NaN);
  for (let y = 5; y < 15; y++) for (let x = 5; x < 15; x++) floods[y * 20 + x] = x < 10 ? 100 : 400;
  const c = cast({ w: 20, h: 20, floods }, { width: 40, height: 40, x: 0.5, y: 0.5, scale: 5, turn: 0, flat: 1, depth: Infinity });
  const mean = (level: number) => {
    const xs = [...c.at].filter((_, k) => c.floods[k] === level).map((i) => i % 40);
    return xs.reduce((a, b) => a + b, 0) / xs.length;
  };
  expect(mean(100)).toBeLessThan(mean(400));
});

const DASHBOARD = {
  slug: 'l', title: 'Lake', title_en: 'Lake', title_sl: 'Lake', access_class: 'public', version: 1, updated_at: '2026-12-22T06:00:00Z', may_edit: false,
  spec: { layout: [{ id: 's', x: 0, y: 0, w: 12, h: 11 }], filters: { period: '7d' }, widgets: { s: { type: 'lake', view: 'scene' } } },
};
async function open(data: History, view = 'scene') {
  choose(null);
  stubApi({
    'GET /api/v1/auth/me': { body: person('analyst') },
    'GET /api/v1/quantities': { body: { items: [] } },
    'GET /api/v1/ready': { body: { status: 'ok', database: true, loader_lag_s: 1 } },
    'GET /api/v1/alerts': { body: { items: [], attribution: [] } },
    'GET /api/v1/dashboards/l': { body: { ...DASHBOARD, spec: { ...DASHBOARD.spec, widgets: { s: { type: 'lake', view } } } } },
    'GET /api/v1/lakes/cerknica/history': { body: data },
  });
  await renderApp('/dashboards/l');
  return view === 'scene' ? screen.findByRole('slider', {}, { timeout: 10_000 }) : document.body;
}

test('the slider begins today, moves by keys, and says every day in words', async () => {
  const slider = await open(history());
  expect(slider).toHaveAttribute('aria-valuetext', expect.stringMatching(/^22 December 2023: level 342 cm, about .* \(between .* and .*\)/));
  expect(screen.getByText('The area is calculated by us from the level at Dolenje Jezero, not measured.')).toBeInTheDocument();
  expect(screen.getByText(/There is no forecast of the lake yet/)).toBeInTheDocument();
  await userEvent.setup().click(screen.getByRole('button', { name: 'Play' })); // from today: how the flood came
  await userEvent.setup().click(screen.getByRole('button', { name: 'Pause' }));
  expect(slider).toHaveAttribute('aria-valuetext', expect.stringMatching(/^\d+ June 2022/));
  await userEvent.setup().click(screen.getByRole('button', { name: 'Today' }));
  fireEvent.keyDown(slider, { key: 'ArrowRight' }); // without a forecast there is nothing after today
  expect(slider).toHaveAttribute('aria-valuetext', expect.stringContaining('22 December 2023'));
  fireEvent.keyDown(slider, { key: 'PageDown' });
  expect(slider).toHaveAttribute('aria-valuetext', expect.stringContaining('22 December 2022: level 300 cm'));
  await userEvent.setup().click(screen.getByRole('button', { name: /Highest water/ }));
  expect(slider).toHaveAttribute('aria-valuetext', expect.stringMatching(/level 654 cm, The area is not known/));
  await userEvent.setup().click(screen.getByRole('button', { name: /Longest dry time, 2021/ }));
  for (let n = 0; n < 2; n++) await userEvent.setup().click(screen.getByRole('button', { name: '+ 1 year' })); // into the gap
  expect(screen.getAllByText('No level was published for this day.').length).toBeGreaterThan(0);
});

test('the coming weeks name the earlier years as what they are, with a forecast and without one', async () => {
  const board = (data: History) => open(data, 'weeks');
  await board(history({ forecast: FORECAST }));
  expect(await screen.findByText('earlier years, not a forecast')).toBeInTheDocument();
  expect(screen.getByText(/24 December 2023:.*expected 360 cm, probably between 300 and 500\. In one earlier year it was 335 cm\./)).toBeInTheDocument();
  expect(screen.getByText(/rain is hardly foreseen/)).toBeInTheDocument();
  cleanup();
  await board(history({ forecast: { ...FORECAST!, issued_at: null, days: [] } }));
  expect(await screen.findByText('earlier years, not a forecast')).toBeInTheDocument();
  expect(screen.getByText(/There is no forecast of the lake yet/)).toBeInTheDocument();
  expect(screen.queryByText('forecast, 9 of 10 cases')).not.toBeInTheDocument();
});

test('a day ahead is called a forecast and shown with its range', async () => {
  const slider = await open(history({ forecast: FORECAST }));
  fireEvent.keyDown(slider, { key: 'ArrowRight' });
  const card = screen.getByRole('heading', { name: '23 December 2023' }).closest('section')!;
  expect(within(card).getByText('Forecast, not certain')).toBeInTheDocument();
  expect(within(card).getByText(/\(330–380\)/)).toBeInTheDocument();
  expect(screen.getByText(/lowest \(solid\) and the highest shore \(dashed\)/)).toBeInTheDocument();
  expect(screen.getByText('Forecast for tomorrow')).toBeInTheDocument();
  expect(screen.queryByText(/There is no forecast/)).not.toBeInTheDocument();
  expect(screen.queryByText(/rain is hardly foreseen/)).not.toBeInTheDocument();
  fireEvent.keyDown(slider, { key: 'ArrowRight' }); // beyond the days for which rain is foreseen
  expect(screen.getByText(/More than 1 days ahead rain is hardly foreseen/)).toBeInTheDocument();
  expect(slider).toHaveAttribute('aria-valuetext', expect.stringMatching(/level 360 cm, The area is not given: the level may rise above/));
});
