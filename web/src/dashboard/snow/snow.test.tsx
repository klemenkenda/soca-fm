import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router';

import i18n from '../../i18n';
import { choose, dateAt, KEYS, meanOf, Snow, winterSlot, type Record3 } from './data';
import { All, Ranking, SameDay, Winter } from './Pictures';
import { Scene } from './Scene';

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
    expect(screen.getByText('500 cm')).toBeInTheDocument();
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
