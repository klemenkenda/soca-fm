// Dust and noise in a municipality, as `/org/{slug}/boards/air-noise` gives them, and what is read from them.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../../api/client';

export type AirNoise = Schemas['AirNoise'];
export type AirPlace = Schemas['AirPlace'];
export type Dust = Schemas['Dust'];
export type Gases = Schemas['Gases'];
export type GasPlace = Schemas['GasPlace'];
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

/** WHO's value of nitrogen dioxide for a day. */
export const whoNo2 = (gases: Gases): number => gases.limits.no2?.find((l) => l.who === 'who' && l.over === 'day')?.value ?? Infinity;

/** The station in the municipality with the most nitrogen dioxide over the last 24 hours. */
export function mostNo2(gases: Gases | null | undefined): { place: GasPlace; value: number; limit: number } | null {
  const all = (gases?.no2 ?? []).flatMap((place) => (place.own && place.last_24h != null ? [{ place, value: place.last_24h, limit: whoNo2(gases!) }] : []));
  return all.sort((a, b) => b.value - a.value)[0] ?? null;
}

/** The station in the municipality with the most ozone, when it is above one of its two values; told in its season only. */
export function highOzone(gases: Gases | null | undefined): { place: GasPlace; value: number; limit: number; over: 'hour' | 'eight_hours' } | null {
  if (!gases?.ozone_season) return null;
  const limit = (over: string) => gases.limits.o3?.find((l) => l.over === over)?.value ?? Infinity;
  const above = (over: 'hour' | 'eight_hours', of: (p: GasPlace) => number | null | undefined) =>
    gases.o3.flatMap((place) => ((of(place) ?? 0) > limit(over) && place.own ? [{ place, value: of(place)!, limit: limit(over), over }] : [])).sort((a, b) => b.value - a.value);
  return [...above('hour', (p) => p.value), ...above('eight_hours', (p) => p.highest_8h)][0] ?? null;
}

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

export type Found = { place: AirPlace; dust: Dust };
/** Up to so many places each has its pictures; of more, the three below. */
const ALL = 4;

/** The places with pictures: the one with the most dust over the last 24 hours, the one that was picked (until then the
 * next one down) and the official station. In the municipality itself where it can be. `rest`: what can be picked. */
export function picturedOf(found: Found[], picked: number | null): { shown: Found[]; rest: Found[]; third: number | null } {
  if (found.length <= ALL) return { shown: found, rest: [], third: null };
  const down = found
    .filter((f) => f.dust.last_24h != null)
    .sort((a, b) => Number(b.place.own) - Number(a.place.own) || b.dust.last_24h! - a.dust.last_24h!);
  const official = found.find((f) => f.place.official && f.place.own) ?? found.find((f) => f.place.official);
  const worst = down[0] ?? found[0]!;
  const rest = found.filter((f) => f !== worst && f !== official);
  const third = rest.find((f) => f.place.entity_id === picked) ?? down.find((f) => rest.includes(f)) ?? rest[0];
  const shown = [worst, third, official].filter((f, i, all): f is Found => f !== undefined && all.indexOf(f) === i);
  return { shown, rest, third: third?.place.entity_id ?? null };
}

/** Those among the shown that have something, or else the first of all that has. */
export function having(shown: Found[], found: Found[], has: (f: Found) => unknown): Found[] {
  const some = shown.filter(has);
  return some.length > 0 ? some : found.filter(has).slice(0, 1);
}

export type Verdict = 'more' | 'same' | 'less';
/** Whether the dust in some hours differs from the others by more than a fifth. */
export function verdict(c: Schemas['Compared']): Verdict {
  if (c.mean > 1.2 * c.mean_else) return 'more';
  return c.mean < 0.8 * c.mean_else ? 'less' : 'same';
}
