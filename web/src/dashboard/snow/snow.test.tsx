import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router';

import i18n from '../../i18n';
import { choose, dateAt, KEYS, meanOf, Snow, winterSlot, type Record3 } from './data';
import { All, Ranking, SameDay, Winter } from './Pictures';
import { LEVELS, Pace } from './pace';
import { rankOf, Scene } from './Scene';
import { daylight, NOTHING, reach, weatherAround, weatherOf } from './weather';

// Invented: three winters. The second has the most snow, on two days alike; the last is not over.
const START = Date.UTC(2000, 7, 1);
const index = (y: number, m: number, d: number) => (Date.UTC(y, m - 1, d) - START) / 86_400_000;
const depth: (number | null)[] = Array.from({ length: index(2002, 12, 16) + 1 }, () => 0);
const fill = (a: number, b: number, v: number | null) => depth.fill(v, a, b + 1);
fill(index(2000, 11, 10), index(2001, 6, 8), 100);
fill(index(2001, 10, 1), index(2002, 7, 3), 200);
fill(index(2002, 4, 5), index(2002, 4, 6), 500);
fill(index(2002, 2, 1), index(2002, 2, 5), null);
fill(index(2002, 12, 1), index(2002, 12, 16), 55);
const raw = {
  first: '2000-08-01',
  // the temperature goes on for two days without a depth
  series: [KEYS[0], KEYS[1], KEYS[2]].map((key, k) => ({ key, series_id: k + 1, entity_id: 7, unit: 'cm', values: k === 0 ? depth : k === 1 ? depth.map((_, i) => (i === index(2002, 4, 5) ? 60 : 0)) : [...depth.map(() => -3), 1, 1] })),
  attribution: [],
} as unknown as Record3;
const snow = new Snow(raw);

const show = (what: ReactElement, live = new Date().toISOString()) => {
  const client = new QueryClient();
  client.setQueryData(['snow-live'], { latest: { ts: live, value: -4 } });
  return render(<QueryClientProvider client={client}><MemoryRouter>{what}</MemoryRouter></QueryClientProvider>);
};

beforeEach(async () => {
  await i18n.changeLanguage('en');
});
afterEach(() => act(() => choose(null)));

describe('the snow at Kredarica', () => {
  it('counts winters from August to July and ends with the last depth', () => {
    expect(snow.date(snow.today).toISOString()).toContain('2002-12-16');
    expect(snow.winters.map((w) => [w.year, w.deepest, w.whole])).toEqual([[2000, 100, true], [2001, 500, true], [2002, 55, false]]);
    expect(snow.date(snow.winters[1]!.on).toISOString()).toContain('2002-04-05');
    expect(snow.winters[0]!.cover.days).toBe(index(2001, 6, 8) - index(2000, 11, 10) + 1);
    // a cover is not known to go on through days without a value
    expect(snow.date(snow.winters[1]!.cover.from).toISOString()).toContain('2002-02-06');
    expect(meanOf(snow, 2000, 2001, (w) => w.deepest)).toBe(300);
    expect(meanOf(snow, 2000, 2002, (w) => w.deepest)).toBeNull();
  });
  it('has every date at one place of the winter, and finds it again', () => {
    expect([winterSlot(new Date(Date.UTC(2001, 7, 1))), winterSlot(new Date(Date.UTC(2001, 6, 31)))]).toEqual([0, 365]);
    for (const slot of [0, 100, 212, 365]) expect(winterSlot(dateAt(slot))).toBe(slot);
  });
  it('says the date of the last value, and goes to the deepest snow', () => {
    show(<Scene snow={snow} />);
    expect(screen.getByRole('heading', { name: '16 December 2002' })).toBeInTheDocument();
    expect(screen.getByText(/The last value we have is of 16 December 2002. That is [\d,]+ days ago/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Deepest snow, 5 Apr 2002 \(500 cm\)/ }));
    // on the card and at the pole
    expect(screen.getAllByText('500 cm')).toHaveLength(2);
    expect(screen.getByText(/60 cm of new snow/)).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole('slider'), { key: 'PageDown' });
    expect(screen.getByRole('slider')).toHaveAttribute('aria-valuetext', '5 April 2001: 100 cm of snow');
  });
  it('says since when the station is silent, and nothing while it reports', () => {
    const { unmount } = show(<Scene snow={snow} />);
    expect(screen.queryByText(/missing from ARSO/)).toBeNull();
    unmount();
    show(<Scene snow={snow} />, '2002-12-18T20:40:00Z');
    expect(screen.getByText(/have been missing from ARSO's feed since 18 December 2002 at 21:40/)).toBeInTheDocument();
  });
  it('says so where nothing is known, and does not call a bare place 0 cm', () => {
    show(<Scene snow={snow} />);
    act(() => choose(index(2002, 2, 3)));
    expect(screen.getByText('No depth is known for this day.')).toBeInTheDocument();
    act(() => choose(index(2001, 9, 1)));
    expect(screen.getByText('no snow cover')).toBeInTheDocument();
  });
  it('draws more lightly at once when frames are late, and finely again only after a while', () => {
    const p = new Pace();
    const run = (ms: number, seconds: number) => { for (let t = 0; t < seconds * 1000; t += ms) p.frame(ms); };
    run(16.7, 20);
    expect(p.level).toBe(0);
    p.frame(5000); // a tab that was hidden
    expect(p.level).toBe(0);
    run(60, 1);
    expect(p.level).toBeGreaterThan(0);
    run(60, 3);
    expect(p.level).toBe(LEVELS.length - 1);
    run(16.7, 3);
    expect(p.level).toBe(LEVELS.length - 1);
    run(16.7, 5);
    expect(p.level).toBe(LEVELS.length - 2);
    // the next step back takes longer
    run(16.7, 8);
    expect(p.level).toBe(LEVELS.length - 2);
  });
  it('says in words where a depth stands among the other years', () => {
    const others = Array.from({ length: 71 }, (_, i) => i);
    expect([3, 10, 35, 55, 70].map((v) => rankOf(v, others))).toEqual(['muchLess', 'less', 'about', 'more', 'muchMore']);
    // a summer without snow in any year is nothing out of the ordinary
    expect(rankOf(0, others.map(() => 0))).toBe('about');
  });
  it('draws snowfall, sun and thaw only from what was measured', () => {
    const day = index(2002, 12, 1); // the first day of a cover of 55 cm, without new snow
    const on = (part: number, v: number) => { const m: (number | null)[][] = [[], [], []]; m[part]![day] = v; return { sunshine: m[0]!, cloud: m[1]!, warmest: m[2]! }; };
    const of = (i: number, m = NOTHING) => weatherOf(snow, m, [], i);
    expect(of(day)).toMatchObject({ depth: 55, falling: 0, thaw: 0, middle: 0 });
    expect(of(index(2002, 4, 5)).falling).toBeGreaterThan(0.9);
    // sunshine first, then cloud, and without both no sunny day
    expect(of(day, on(0, 9)).sun).toBe(1);
    expect(of(day, on(1, 100)).sun).toBe(0);
    expect(of(day).sun).toBeLessThan(0.5);
    // the snow got less on 7 April 2002: it thaws only if it was above zero
    const less = index(2002, 4, 7);
    const warm = (v: number) => ({ ...NOTHING, warmest: Object.assign([], { [less]: v }) as number[] });
    expect([of(less, warm(4)).thaw, of(less, warm(-4)).thaw, of(less).thaw]).toEqual([1, 0, 0]);
    // paused it is the day itself, at speed the mean of the days around
    expect(reach(null)).toEqual([0, 0]);
    expect(weatherAround(snow, NOTHING, [], less, ...reach(null))).toEqual(of(less));
    const [near, far] = reach(120);
    expect(weatherAround(snow, NOTHING, [], less, near, far).depth).toBeGreaterThan(of(less).depth);
    expect([daylight(new Date(Date.UTC(2002, 5, 21))), daylight(new Date(Date.UTC(2002, 11, 21)))].map(Math.round)).toEqual([16, 8]);
  });
  it('ranks only winters that are over', () => {
    show(<Ranking snow={snow} />);
    expect(screen.getByText(/Winter 2002\/03: 55 cm, 1 December 2002; not over yet, so not ranked/)).toBeInTheDocument();
    act(() => choose(index(2002, 4, 5)));
    expect(screen.getByText(/Winter 2001\/02: 500 cm, 5 April 2002; place 1 of 2/)).toBeInTheDocument();
    expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(4);
  });
  it('draws the other pictures', () => {
    show(<><Winter snow={snow} /><SameDay snow={snow} /><All snow={snow} /></>);
    expect(screen.getByRole('img', { name: /in the winter 2002\/03, and in all others/ })).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /on 16 December in every year/ })).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /every day, 2000 to 2003/ })).toBeInTheDocument();
  });
});
