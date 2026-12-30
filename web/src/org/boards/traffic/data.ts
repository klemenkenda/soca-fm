// The road counters and the bicycle stations of a municipality, as `/org/{slug}/boards/traffic` gives them.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../../api/client';

export type RoadsBikes = Schemas['RoadsBikes'];
export type Counter = Schemas['RoadCounter'];
export type Direction = Schemas['RoadDirection'];
export type Station = Schemas['PlaceValues'];

export function useTraffic(slug: string, area: 'own' | 'around') {
  return useQuery({
    queryKey: ['org-traffic', slug, area],
    queryFn: () => unwrap(api.GET('/api/v1/org/{slug}/boards/traffic', { params: { path: { slug }, query: { area } } })),
    staleTime: 120_000,
    refetchInterval: 300_000,
  });
}

/** More counters than this are no list any more: the slowest of them are, and all are on a map. */
export const MANY = 12;
export const SHOWN = 8;
/** The speed now against the usual one, of the slower direction; null where none is known. */
export const shareOf = (c: Counter): number | null => {
  const all = c.directions.flatMap(({ now }) => (now?.speed != null && now.usual_speed ? [now.speed / now.usual_speed] : []));
  return all.length > 0 ? Math.min(...all) : null;
};
/** The slowest first, those without a speed last. */
export const bySlowness = (counters: Counter[]): Counter[] => [...counters].sort((a, b) => (shareOf(a) ?? Infinity) - (shareOf(b) ?? Infinity));

/** Below this share of the usual speed the traffic is slow. */
const SLOW = 0.7;
export const isSlow = (d: Direction): boolean => d.now?.speed != null && d.now.usual_speed != null && d.now.speed < SLOW * d.now.usual_speed;

export interface Slow {
  counter: Counter;
  direction: Direction;
}
/** Where the traffic is slowest against the usual speed, in the municipality itself; null where nowhere. */
export function slowestOf(data: RoadsBikes): Slow | null {
  const share = ({ direction: { now } }: Slow) => now!.speed! / now!.usual_speed!;
  const all = data.counters.filter((c) => c.own).flatMap((counter) => counter.directions.filter(isSlow).map((direction) => ({ counter, direction })));
  return all.sort((a, b) => share(a) - share(b))[0] ?? null;
}

export interface Busy {
  ts: string;
  /** Per cent more than usual, less when negative. */
  more: number;
}
/** All vehicles of the newest hour against the usual, over the directions that have both for that hour. */
export function busyOf(data: RoadsBikes): Busy | null {
  const hours = data.counters.filter((c) => c.own).flatMap((c) => c.directions.flatMap((d) => (d.hour?.usual != null ? [d.hour] : [])));
  const ts = hours.map((h) => h.ts).sort((a, b) => Date.parse(a) - Date.parse(b)).at(-1);
  if (!ts) return null;
  const same = hours.filter((h) => h.ts === ts);
  const usual = same.reduce((a, h) => a + (h.usual ?? 0), 0);
  return usual > 0 ? { ts, more: Math.round((100 * same.reduce((a, h) => a + h.vehicles, 0)) / usual - 100) } : null;
}

/** Free bicycles over the stations of the municipality; null where no station has a count. */
export function freeBikes(data: RoadsBikes): number | null {
  const counts = data.bikes.filter((b) => b.own).flatMap((b) => b.values.bikes_available?.value ?? []);
  return counts.length > 0 ? counts.reduce((a, b) => a + b, 0) : null;
}
