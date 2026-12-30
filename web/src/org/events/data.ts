// Finding single events of the municipality: which kinds there are to choose from, the period, and what is left out.
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';
import type { EventItem } from '../../api/queries';
import { inWeek } from '../../important';

/** The kinds to choose from, by the types that each stands for. */
export const KINDS = {
  accidents: ['traffic_accident', 'reported_accident'],
  interventions: ['intervention'],
  outages: ['power_cut', 'grid_outage'],
  roads: ['road_event', 'roadworks'],
  warnings: ['official_warning'],
  earthquakes: ['earthquake'],
  heat: ['satellite_hotspot', 'satellite_heat_known'],
  lightning: ['lightning'],
} as const;
export type Kind = keyof typeof KINDS;
/** Flashes are so many that they would hide all else: only when they are asked for. */
const ASKED_FOR: Kind[] = ['lightning'];
export const USUAL: string[] = (Object.keys(KINDS) as Kind[]).filter((k) => !ASKED_FOR.includes(k)).flatMap((k) => [...KINDS[k]]);

/** Help to an ill person is nobody's business, not even that it was given: not in the list, and no page of its own. */
const PRIVATE = new Set(['intervention_medical']);
export const isPrivate = (type: string) => PRIVATE.has(type);

type Types = ReadonlyMap<string, { code: string; parent?: string | null }>;
/** The types to ask for. The API takes a type for all below it, so one with something private below it is asked for
 * by the others below it, by name. */
export function askedFor(chosen: string[], known: Types): string[] {
  const valid = chosen.filter((c) => known.has(c) && !isPrivate(c));
  return [...new Set((valid.length > 0 ? valid : USUAL).flatMap((code) => {
    const below = [...known.values()].filter((x) => x.parent === code).map((x) => x.code);
    return below.some(isPrivate) ? below.filter((c) => !isPrivate(c)) : [code];
  }))]; // prettier-ignore
}

const ZONE = 'Europe/Ljubljana';
const DAY = /^\d{4}-\d{2}-\d{2}$/;
export const isDay = (day: string | null): day is string => !!day && DAY.test(day) && !Number.isNaN(Date.parse(day));
export const dayOf = (at: number | string) => new Intl.DateTimeFormat('en-CA', { timeZone: ZONE }).format(new Date(at));
/** The instant at which a day begins in Slovenia, one or two hours before midnight UTC; `after`: so many days later. */
export function startOf(day: string, after = 0): string {
  const midnight = Date.parse(day) + after * 86_400_000;
  const wanted = new Date(midnight).toISOString().slice(0, 10);
  const summer = midnight - 2 * 3_600_000;
  return new Date(dayOf(summer) === wanted ? summer : midnight - 3_600_000).toISOString();
}

export interface Search {
  types: string[];
  from?: string;
  to?: string;
  municipality: number[];
}
type Page = Schemas['EventPage'];

export function useFound({ types, from, to, municipality }: Search, on: boolean) {
  return useInfiniteQuery({
    queryKey: ['org-events', types.join(), from, to, municipality.join()],
    enabled: on,
    queryFn: ({ pageParam }) =>
      unwrap(api.GET('/api/v1/events', { params: { query: { type: types, start: from && startOf(from), end: to && startOf(to, 1), municipality, limit: 100, cursor: pageParam ?? undefined } } })) as Promise<Page>,
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next ?? null,
    staleTime: 60_000,
  }); // prettier-ignore
}

const HOUR = 3_600_000;
const isLive = (e: EventItem) => e.type.startsWith('intervention') && e.attrs.live === true;
/** Until when the report of the interventions reaches: the live list has the same ones, under names that do not match. */
export function reportEnd(events: EventItem[]): number | null {
  const last = events.filter((e) => e.type.startsWith('intervention') && !isLive(e)).sort((a, b) => Date.parse(b.t_start) - Date.parse(a.t_start))[0];
  if (!last) return null;
  return last.attrs.time_precision === 'day' ? Date.parse(startOf(dayOf(last.t_start), 1)) : Date.parse(last.t_start) + HOUR;
}

/** The end of the report here, whatever is searched for: a search for one kind would not see it. */
export function useReportEnd(types: string[], municipality: number[], on: boolean) {
  return useQuery({
    queryKey: ['org-report-end', types.join(), municipality.join()],
    enabled: on,
    queryFn: async () => {
      const page = (await unwrap(api.GET('/api/v1/events', { params: { query: { type: types, municipality, limit: 1000 } } }))) as Page;
      return reportEnd(page.items);
    },
    staleTime: 600_000,
  });
}

/** Each thing once: of an earthquake that two services have one, of an intervention the report where it reaches. */
export function once(events: EventItem[], end: number | null): EventItem[] {
  const quakes = new Set(inWeek(events.filter((e) => e.type === 'earthquake')));
  return events.filter((e) => !isPrivate(e.type) && (e.type !== 'earthquake' || quakes.has(e)) && !(isLive(e) && end !== null && Date.parse(e.t_start) <= end));
}

/** By the month of Slovenia in which they began, in the order they come. */
export function byMonth(events: EventItem[]): { month: string; events: EventItem[] }[] {
  const out: { month: string; events: EventItem[] }[] = [];
  for (const e of events) {
    const month = dayOf(e.t_start).slice(0, 7);
    if (out.at(-1)?.month === month) out.at(-1)!.events.push(e);
    else out.push({ month, events: [e] });
  }
  return out;
}

export function useOne(id: number) {
  return useQuery({
    queryKey: ['event', id],
    enabled: Number.isSafeInteger(id) && id > 0,
    queryFn: () => unwrap(api.GET('/api/v1/events/{event_id}', { params: { path: { event_id: id } } })),
    staleTime: 60_000,
  });
}
