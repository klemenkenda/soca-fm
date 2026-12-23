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

/** How many of the others had a weaker strongest gust, and how many were shorter. */
export const standing = (storm: Storm, storms: readonly Storm[]) => ({
  weaker: storms.filter((s) => s.gust < storm.gust).length,
  shorter: storms.filter((s) => s.hours < storm.hours).length,
  others: storms.length - 1,
});
