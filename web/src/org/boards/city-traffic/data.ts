// The car parks and the bicycle stations of a city, as `/org/{slug}/boards/city-traffic` gives them.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../../api/client';

export type City = Schemas['CityTraffic'];
export type Park = Schemas['CarPark'];
export type Station = Schemas['PlaceValues'];

export function useCity(slug: string, area: 'own' | 'around') {
  return useQuery({
    queryKey: ['org-city-traffic', slug, area],
    queryFn: () => unwrap(api.GET('/api/v1/org/{slug}/boards/city-traffic', { params: { path: { slug }, query: { area } } })),
    staleTime: 120_000,
    refetchInterval: 300_000,
  });
}

/** Nearly full: less than this share of the spaces is free. */
const TIGHT = 0.1;
/** The free share of a car park, 0 to 1; null where the count or the number of spaces is not known. */
export const freeShare = (p: Park): number | null => (p.free == null || !p.capacity ? null : p.free / p.capacity);
export const isTight = (p: Park): boolean => p.free === 0 || (freeShare(p) ?? 1) < TIGHT;

/** The fullest first, by share; then those of which only the free spaces are known, then those without a count. */
export const byFullness = (parks: Park[]): Park[] => {
  const rank = (p: Park) => (p.free === 0 ? 0 : (freeShare(p) ?? (p.free == null ? 3 : 2)));
  return [...parks].sort((a, b) => rank(a) - rank(b));
};

const count = (s: Station, code: string) => s.values[code]?.value ?? null;
export const bikesOf = (s: Station) => count(s, 'bikes_available');
export const docksOf = (s: Station) => count(s, 'docks_free');

/** Stations where no bicycle can be taken, where none can be returned, and those of which that is not known. */
export function sortOut(stations: Station[]) {
  const out = stations.filter((s) => bikesOf(s) === null);
  const known = stations.filter((s) => bikesOf(s) !== null);
  const empty = known.filter((s) => bikesOf(s) === 0);
  const full = known.filter((s) => docksOf(s) === 0);
  return { out, empty, full, rest: known.filter((s) => !empty.includes(s) && !full.includes(s)).length, known: known.length };
}
