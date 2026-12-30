// Dust and noise in a municipality, as `/org/{slug}/boards/air-noise` gives them, and what is read from them.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../../api/client';

export type AirNoise = Schemas['AirNoise'];
export type AirPlace = Schemas['AirPlace'];
export type Dust = Schemas['Dust'];
export type Quantity = 'pm2_5' | 'pm10';
export const QUANTITIES: Quantity[] = ['pm2_5', 'pm10'];

export function useAirNoise(slug: string, area: 'own' | 'around') {
  return useQuery({
    queryKey: ['org-air-noise', slug, area],
    queryFn: () => unwrap(api.GET('/api/v1/org/{slug}/boards/air-noise', { params: { path: { slug }, query: { area } } })),
    staleTime: 120_000,
    refetchInterval: 600_000,
  });
}

/** WHO's value for a day: the lower of the two, which the sentence and the counts go by. */
export const whoOf = (data: AirNoise, quantity: Quantity): number => data.limits[quantity]?.find((l) => l.who === 'who')?.value ?? Infinity;

export interface Worst {
  place: AirPlace;
  quantity: Quantity;
  value: number;
  share: number;
}
/** The place in the municipality whose last 24 hours stand highest against WHO's value, of either dust. */
export function worstOf(data: AirNoise): Worst | null {
  const all = data.places
    .filter((p) => p.own)
    .flatMap((place) =>
      QUANTITIES.flatMap((quantity) => {
        const value = place[quantity]?.last_24h;
        return value == null ? [] : [{ place, quantity, value, share: value / whoOf(data, quantity) }];
      }),
    );
  return all.sort((a, b) => b.share - a.share)[0] ?? null;
}

/** The places to show, the official station among them once, at the end when it lies elsewhere. */
export function placesOf(data: AirNoise): AirPlace[] {
  const { places, official } = data;
  return official && !places.some((p) => p.entity_id === official.entity_id) ? [...places, official] : places;
}

export type Verdict = 'more' | 'same' | 'less';
/** Whether the dust in some hours differs from the others by more than a fifth. */
export function verdict(c: Schemas['Compared']): Verdict {
  if (c.mean > 1.2 * c.mean_else) return 'more';
  return c.mean < 0.8 * c.mean_else ? 'less' : 'same';
}
