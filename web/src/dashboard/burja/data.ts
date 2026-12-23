// The burja at Podnanos (D-150): every storm, and the course of one. All of it is public (ARSO).
import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';

export type Storm = Schemas['BurjaStorm'];
export type Storms = Schemas['BurjaStorms'];
export type StormCourse = Schemas['BurjaCourse'];

const LONG = { staleTime: 3_600_000 };
export const useStorms = () => useQuery({ queryKey: ['burja', 'storms'], queryFn: () => unwrap(api.GET('/api/v1/burja/storms')), ...LONG });
export const useCourse = (start: string) =>
  useQuery({ queryKey: ['burja', 'storm', start], queryFn: () => unwrap(api.GET('/api/v1/burja/storm', { params: { query: { start } } })), placeholderData: keepPreviousData, ...LONG });

/** Those worth a button of their own: the strongest, the longest and the newest, each once. */
export function chosenOf(storms: readonly Storm[]): { kind: 'strongest' | 'longest' | 'newest'; storm: Storm }[] {
  if (storms.length === 0) return [];
  const best = (by: (s: Storm) => number) => storms.reduce((a, b) => (by(b) > by(a) ? b : a));
  const all = [
    { kind: 'strongest' as const, storm: best((s) => s.gust) },
    { kind: 'longest' as const, storm: best((s) => s.hours) },
    { kind: 'newest' as const, storm: storms.at(-1)! },
  ];
  return all.filter((a, i) => all.findIndex((b) => b.storm.start === a.storm.start) === i);
}

/** The strongest gust of the storm in the middle, and of the strongest one, m/s. */
export function gustsOf(storms: readonly Storm[]): { middle: number; most: number } | null {
  const all = storms.map((s) => s.gust).sort((a, b) => a - b);
  return all.length ? { middle: (all[Math.floor((all.length - 1) / 2)]! + all[Math.floor(all.length / 2)]!) / 2, most: all.at(-1)! } : null;
}

/** Storms a year by the month in which they began, January first: some months have been measured in more years. */
export function months(storms: readonly Storm[], first: string, last: string): number[] {
  const [from, to] = [Date.parse(first), Date.parse(last)];
  const measured = (year: number, month: number) => Date.UTC(year, month, 15) >= from && Date.UTC(year, month, 15) <= to;
  return Array.from({ length: 12 }, (_, m) => {
    let years = 0;
    for (let y = new Date(from).getUTCFullYear(); y <= new Date(to).getUTCFullYear(); y++) if (measured(y, m)) years++;
    const begun = storms.filter((s) => {
      const d = new Date(s.start);
      return d.getUTCMonth() === m && measured(d.getUTCFullYear(), m);
    });
    return years ? begun.length / years : 0;
  });
}

/** How many of the others had a weaker strongest gust, and how many were shorter. */
export const standing = (storm: Storm, storms: readonly Storm[]) => ({
  weaker: storms.filter((s) => s.gust < storm.gust).length,
  shorter: storms.filter((s) => s.hours < storm.hours).length,
  others: storms.length - 1,
});
