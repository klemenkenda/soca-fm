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

/** What is over is listed without the warnings, which come in many steps and have a page of their own. */
export const PAST = ['intervention', 'traffic_accident', 'reported_accident', 'power_cut'];

export function useWatched(phase: 'now' | 'coming' | 'over', municipality: number[], start?: string) {
  const query = useEventPhase(phase, { type: phase === 'over' ? PAST : WATCHED, municipality, ...(start ? { start } : {}) });
  return { items: query.data?.pages.flatMap((p) => p.items as EventItem[]).filter((e) => e.type !== PRIVATE), credits: query.data?.pages.flatMap((p) => p.attribution) ?? [], more: query.hasNextPage, isError: query.isError };
}

/** All kinds together in each year, or one of them. */
export function yearsOf(calls: Calls, town: number, kind: string): number[] {
  const kinds = calls.towns.find((t) => t.entity_id === town)?.kinds ?? {};
  const some = kind === 'all' ? Object.values(kinds) : [kinds[kind] ?? []];
  return calls.years.map((_, i) => some.reduce((sum, k) => sum + (k[i] ?? 0), 0));
}

const HOUR = 3_600_000;
/** Warnings for one hazard and region that follow each other within the hour are one: from the first to the end of the
 * last, with the highest degree. One that goes on now takes its announced steps with it. */
export function inOne(now: EventItem[], coming: EventItem[]): { now: EventItem[]; coming: EventItem[] } {
  const going = new Set(now);
  const rows: { event: EventItem; now: boolean }[] = [];
  const last = new Map<string, { event: EventItem; now: boolean }>();
  for (const e of [...now, ...coming].sort((a, b) => Date.parse(a.t_start) - Date.parse(b.t_start))) {
    const key = e.type.startsWith('warning_') && typeof e.attrs.area === 'string' ? `${e.type}|${e.attrs.area}` : null;
    const before = key === null ? undefined : last.get(key);
    if (before?.event.t_end && Date.parse(e.t_start) - Date.parse(before.event.t_end) <= HOUR) {
      const [a, b] = [before.event, e];
      const ends = b.t_end && Date.parse(b.t_end) < Date.parse(a.t_end!) ? a.t_end : b.t_end;
      before.event = { ...((b.severity ?? 0) > (a.severity ?? 0) ? b : a), event_id: a.event_id, t_start: a.t_start, t_end: ends };
      before.now ||= going.has(e);
      continue;
    }
    const row = { event: e, now: going.has(e) };
    rows.push(row);
    if (key !== null) last.set(key, row);
  }
  return { now: rows.filter((r) => r.now).map((r) => r.event), coming: rows.filter((r) => !r.now).map((r) => r.event) };
}

/** The usual year: the median over the whole years that the rates stand on, as one storm lifts a mean for years. */
export function usualOf(calls: Calls, values: number[]): number | null {
  const [from, to] = calls.rate_years ?? [];
  if (from === undefined || to === undefined) return null;
  const some = values.filter((_, i) => calls.years[i]! >= from && calls.years[i]! <= to).sort((a, b) => a - b);
  const half = some.length / 2;
  return some.length === 0 ? null : Number.isInteger(half) ? (some[half - 1]! + some[half]!) / 2 : some[Math.floor(half)]!;
}

/** The year among them that stands out: at least twice the usual one, and by more than a handful. */
export function outlierOf(calls: Calls, values: number[]): { year: number; n: number } | null {
  const usual = usualOf(calls, values);
  const [from, to] = calls.rate_years ?? [];
  if (usual === null) return null;
  const some = calls.years.map((year, i) => ({ year, n: values[i]! })).filter((x) => x.year >= from! && x.year <= to!);
  const top = some.reduce((a, b) => (b.n > a.n ? b : a));
  return top.n >= 2 * usual && top.n - usual >= 10 ? top : null;
}
