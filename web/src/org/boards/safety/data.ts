// What happened in a municipality and its neighbours, as `/org/{slug}/boards/safety` counts it, and what goes on (events).
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../../api/client';
import { useEventPhase, type EventItem } from '../../../api/queries';

export type Safety = Schemas['Safety'];
export type Calls = Schemas['Interventions'];

export function useSafety(slug: string, area: 'own' | 'around') {
  return useQuery({
    queryKey: ['org-safety', slug, area],
    queryFn: () => unwrap(api.GET('/api/v1/org/{slug}/boards/safety', { params: { path: { slug }, query: { area } } })),
    staleTime: 600_000,
  });
}

/** With the types below them. */
export const WATCHED = ['official_warning', 'power_cut', 'intervention'];
export type Watched = 'warnings' | 'cuts' | 'calls';
export const watchedAs = (type: string): Watched => (type.startsWith('intervention') ? 'calls' : type.startsWith('power_cut') ? 'cuts' : 'warnings');

/** Help to ill people is only a part of the yearly numbers: never a line of its own, with its time, in so small a place. */
const PRIVATE = 'intervention_medical';

export function useWatched(phase: 'now' | 'coming' | 'over', municipality: number[], start?: string) {
  const query = useEventPhase(phase, { type: WATCHED, municipality, ...(start ? { start } : {}) });
  return { items: query.data?.pages.flatMap((p) => p.items as EventItem[]).filter((e) => e.type !== PRIVATE), credits: query.data?.pages.flatMap((p) => p.attribution) ?? [], isError: query.isError };
}

/** All kinds together in each year, or one of them. */
export function yearsOf(calls: Calls, town: number, kind: string): number[] {
  const kinds = calls.towns.find((t) => t.entity_id === town)?.kinds ?? {};
  const some = kind === 'all' ? Object.values(kinds) : [kinds[kind] ?? []];
  return calls.years.map((_, i) => some.reduce((sum, k) => sum + (k[i] ?? 0), 0));
}

/** The mean over the whole years that the rates stand on. */
export function meanOf(calls: Calls, values: number[]): number | null {
  const [from, to] = calls.rate_years ?? [];
  if (from === undefined || to === undefined) return null;
  const some = values.filter((_, i) => calls.years[i]! >= from && calls.years[i]! <= to);
  return some.length > 0 ? some.reduce((a, b) => a + b, 0) / some.length : null;
}
