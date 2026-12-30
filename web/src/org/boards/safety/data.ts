// What happened in a municipality and its neighbours, as `/org/{slug}/boards/safety` counts it, and what goes on (events).
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../../api/client';
import { useEventPhase, type EventItem } from '../../../api/queries';
import { ZONE } from '../../../format';

export type Safety = Schemas['Safety'];
export type Calls = Schemas['Interventions'];

export function useSafety(slug: string, area: 'own' | 'around', on = true) {
  return useQuery({
    queryKey: ['org-safety', slug, area],
    enabled: on,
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

const dayOf = (ts: string) => new Date(ts).toLocaleDateString('en-CA', { timeZone: ZONE });
/**
 * The live list and the yearly report have the same interventions under ids that cannot be matched: the report counts for
 * the days before its last one, the live list from that day on, as the last day of a report may not be whole.
 */
export function once(events: EventItem[], until: string | undefined): EventItem[] {
  if (!until) return events;
  return events.filter((e) => watchedAs(e.type) !== 'calls' || (e.attrs.live === true) === (dayOf(e.t_start) >= until));
}

/** `until`: the last day of the yearly report. */
export function useWatched(phase: 'now' | 'coming' | 'over', municipality: number[], until: string | undefined, start?: string) {
  const query = useEventPhase(phase, { type: WATCHED, municipality, ...(start ? { start } : {}) });
  return { items: query.data && once(query.data.pages.flatMap((p) => p.items as EventItem[]), until).filter((e) => e.type !== PRIVATE), credits: query.data?.pages.flatMap((p) => p.attribution) ?? [], isError: query.isError };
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
