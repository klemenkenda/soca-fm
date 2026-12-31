// What the sensors in the river tell. A place counts as one of sensors when its oxygen is measured now; places where
// samples were taken in the past answer to the same quantity, with values that are months old.
import { useQueries, useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../../api/client';
import { useLatestIn } from '../../api';

export type Entity = Schemas['EntityDetail'];
export type Measured = Entity['series'][number];
export type Values = Schemas['SeriesData'];
type Item = Schemas['LatestItem'];

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
/** What the sensors measure, in the order of the page. */
export const QUANTITIES = ['water_temperature', 'water_oxygen', 'water_oxygen_saturation', 'water_ph', 'water_redox'] as const;
export type Quantity = (typeof QUANTITIES)[number];
/** The course goes back so far. */
export const BACK_DAYS = 14;
/** Fewer whole days than this make no usual day. */
export const LEAST_DAYS = 5;
/** A day is whole with values in at least so many of its hours. */
const WHOLE_DAY = 18;
/** Silence as long as this is said. */
const SILENT = 6 * HOUR;
/** What cannot be less than nothing: its scale does not go below 0. */
export const NEVER_BELOW_0 = new Set<string>(['discharge', 'water_oxygen', 'water_oxygen_saturation']);
/** Values older than this are not of sensors that are there now. */
const GONE = 30 * DAY;
const OLD = 3 * HOUR;
export const isOld = (ts: string, now: number) => now - Date.parse(ts) > OLD;

/** The place of the sensors, and those of samples, the newest first. */
export function placesOf(items: Item[], now: number): { probe: Item | null; samples: Item[] } {
  const byAge = [...items].sort((a, b) => Date.parse(b.ts) - Date.parse(a.ts));
  const probe = byAge.find((x) => now - Date.parse(x.ts) < GONE) ?? null;
  return { probe, samples: byAge.filter((x) => x !== probe && now - Date.parse(x.ts) >= GONE) };
}

export const entityQuery = (id: number) => ({
  queryKey: ['river-place', id],
  queryFn: () => unwrap(api.GET('/api/v1/entities/{entity_id}', { params: { path: { entity_id: id } } })),
  staleTime: 60_000,
  refetchInterval: 300_000,
}); // prettier-ignore

/** The sensors of the municipality with their newest values; `places.data` without a probe: there are none. */
export function useProbe(municipality: number, now: number) {
  const places = useLatestIn('water_oxygen', [municipality]);
  const found = places.data ? placesOf(places.data.items, now) : null;
  const id = found?.probe?.entity_id;
  const entity = useQuery({ ...entityQuery(id ?? 0), enabled: id !== undefined });
  return { places, found, entity };
}

export const riverOf = (e: Entity): string | null => {
  const water = (e.attrs as Record<string, unknown>).water_body;
  return typeof water === 'string' ? water : null;
};

/** A series with a newest value. */
type Told = Measured & { latest: NonNullable<Measured['latest']> & { value: number } };

/** The freshest series of a quantity that has a value. */
export function seriesOf(e: Entity, quantity: string): Told | null {
  const all = e.series.filter((s): s is Told => s.quantity === quantity && s.latest?.value != null);
  return all.sort((a, b) => Date.parse(b.latest.ts) - Date.parse(a.latest.ts))[0] ?? null;
}

/** The API's answer of values is text only when CSV is asked for: hence `as` below.
 * Means of hours over the last days. */
export function useHours(ids: number[]) {
  return useQueries({
    queries: ids.map((id) => ({
      queryKey: ['series-hours', id, BACK_DAYS],
      queryFn: () => unwrap(api.GET('/api/v1/series/{series_id}/data', { params: { path: { series_id: id }, query: { start: new Date(Date.now() - BACK_DAYS * DAY).toISOString(), resolution: '1h' as const } } })) as Promise<Values>,
      staleTime: 300_000,
      refetchInterval: 600_000,
    })),
    combine: (all) => ({
      of: new Map(all.flatMap((x, i) => (x.data ? [[ids[i]!, x.data] as const] : []))),
      isError: all.some((x) => x.isError),
    }),
  }); // prettier-ignore
}

const hourOf = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', hourCycle: 'h23', timeZone: 'Europe/Ljubljana' });
const dayOf = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Ljubljana' });

export interface UsualDay {
  /** For each hour of the day in Slovenia; null where nothing was measured. */
  hours: ({ mean: number; low: number; high: number } | null)[];
  days: number;
}
/** How a day goes: each hour of it over the whole days. Of days with holes one hour would be the mean of other days than
 * the next, and the difference between them that of the days. */
export function usualDay(ts: string[], value: (number | null)[]): UsualDay {
  const byDay = new Map<string, Map<number, number>>();
  ts.forEach((s, i) => {
    const v = value[i];
    if (v == null) return;
    const t = new Date(s);
    const day = byDay.get(dayOf.format(t)) ?? new Map<number, number>();
    byDay.set(dayOf.format(t), day.set(Number(hourOf.format(t)), v));
  });
  const days = [...byDay.values()].filter((d) => d.size >= WHOLE_DAY);
  const at = Array.from({ length: 24 }, (_, h) => days.flatMap((d) => d.get(h) ?? []));
  return {
    hours: at.map((vs) => (vs.length === 0 ? null : { mean: vs.reduce((a, v) => a + v, 0) / vs.length, low: Math.min(...vs), high: Math.max(...vs) })),
    days: days.length,
  };
}

export type Forecast = Schemas['SeriesForecast'];
export interface DayAhead {
  /** The middle of the day: its value is the mean of all of it, and is stamped with its end. */
  at: number;
  today: boolean;
  p10: number;
  p50: number;
  p90: number;
}
/** The forecast days from today on; nothing where the forecast is not one of days. */
export function daysAhead(f: Forecast | undefined, now: number): DayAhead[] {
  if (!f?.forecast?.step.startsWith('1 day')) return [];
  const today = dayOf.format(now);
  return f.forecast.values.flatMap(({ ts, p10, p50, p90 }) => {
    const at = Date.parse(ts) - DAY / 2;
    const day = dayOf.format(at);
    return p10 == null || p50 == null || p90 == null || day < today ? [] : [{ at, today: day === today, p10, p50, p90 }];
  });
}

/** The highest value of a forecast by the hour in the next three days. */
export function highestAhead(f: Forecast | undefined, now: number): { ts: string; value: number } | null {
  const coming = (f?.forecast?.values ?? []).flatMap(({ ts, p50 }) => (p50 != null && Date.parse(ts) > now && Date.parse(ts) <= now + 3 * DAY ? [{ ts, value: p50 }] : []));
  return coming.sort((a, b) => b.value - a.value)[0] ?? null;
}

/** When none of the sensors sent anything for long, since their first value here: hours of means, each an hour long. */
export function silences(all: Values[], now: number): { from: number; to: number }[] {
  const there = [...new Set(all.flatMap((d) => d.ts.flatMap((s, i) => (d.value[i] == null ? [] : [Date.parse(s)]))))].sort((a, b) => a - b);
  return there.flatMap((t, i) => {
    const [from, to] = [t + HOUR, there[i + 1] ?? now];
    return to - from >= SILENT ? [{ from, to }] : [];
  });
}

/** Whether a sensor gives whole numbers only: told by the lowest and the highest value of every hour, for a mean is seldom whole. */
export function isWhole(d: Pick<Values, 'min' | 'max'>): boolean {
  const seen = [...(d.min ?? []), ...(d.max ?? [])].filter((v): v is number => v != null);
  return seen.length > 0 && seen.every(Number.isInteger);
}

/** Kilometres between two places, exact enough for a neighbourhood. */
export function kmBetween(a: { lon: number; lat: number }, b: { lon: number; lat: number }): number {
  const x = (a.lon - b.lon) * 111.32 * Math.cos((a.lat * Math.PI) / 180);
  return Math.hypot(x, (a.lat - b.lat) * 110.57);
}

/** The air temperature measured nearest to a place and not farther than 15 km. */
export function useAir(at: { lon: number; lat: number } | null, now: number) {
  const list = useQuery({
    queryKey: ['air-near', at?.lon, at?.lat],
    enabled: at !== null,
    queryFn: () => unwrap(api.GET('/api/v1/latest', { params: { query: { quantity: 'air_temperature', bbox: [at!.lon - 0.2, at!.lat - 0.14, at!.lon + 0.2, at!.lat + 0.14].map((x) => x.toFixed(3)).join() } } })),
    staleTime: 600_000,
  }); // prettier-ignore
  const near = at && (list.data?.items ?? []).flatMap((x) => (x.lon == null || x.lat == null || isOld(x.ts, now) ? [] : [{ ...x, km: kmBetween(at, { lon: x.lon, lat: x.lat }) }]));
  return near?.filter((x) => x.km <= 15).sort((a, b) => a.km - b.km)[0] ?? null;
}

/** All samples of a series, as they were taken. */
export function useSamples(id: number | null) {
  return useQuery({
    queryKey: ['river-samples', id],
    enabled: id !== null,
    queryFn: () => unwrap(api.GET('/api/v1/series/{series_id}/data', { params: { path: { series_id: id! }, query: { start: '2000-01-01T00:00:00Z', resolution: 'raw' as const } } })) as Promise<Values>,
    staleTime: Infinity,
  }); // prettier-ignore
}
