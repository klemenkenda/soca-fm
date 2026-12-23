// What the pictures of the buoy Vida are made of: its series by name, their newest values, and the sums.
// The buoy has 56 series at NIB; 42 of them are one thing, the current east and north at 21 depths.
import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';
import { useLatestOf } from '../../api/queries';
import { retryRefused } from '../../api/refused';

export const DAY = 86_400_000;
const SOURCE = 'nib_buoy';
/** ARSO reads the thermometer of the same buoy every half hour and is often fresher than NIB's archive. */
const ARSO_SURFACE = 'arso:hydro:surface:9400:water_temp_c:live';

/** The depths whose current is shown, in metres. At 20 to 22 m the current meter gives several times the speed of the
 *  water above in most years since 2008, which no water does: those are left out, and the page says so. */
export const DEPTHS = Array.from({ length: 18 }, (_, i) => i + 2);

/** What a sensor of the buoy can measure at all; a value outside is a fault, and is said to be one. */
const POSSIBLE: Record<string, [number, number]> = {
  air_temp_c: [-15, 42],
  rh_pct: [0, 100.5],
  sea_temp_3m_c: [2, 34],
  sea_temp_bottom_c: [2, 34],
  salinity_3m_psu: [5, 42],
  dissolved_oxygen_mgl: [0, 20],
  wave_height_mean_m: [0, 6],
  wave_height_max_m: [0, 10],
  wave_dir_mean_deg: [0, 360],
  wind_dir_deg: [0, 360],
};
export const possible = (name: string, v: number) => {
  const range = POSSIBLE[name];
  return !range || (v >= range[0] && v <= range[1]);
};

export type Row = Schemas['QueryData']['series'][number];
export interface Reading {
  value: number;
  ts: string;
  by: 'NIB' | 'ARSO';
  /** Outside what the sensor can measure: not to be shown as a measurement. */
  broken: boolean;
}

/** "nib:buoy:vida:sea_temp_3m_c:30min" -> "sea_temp_3m_c" */
const nameOf = (key: string) => key.split(':')[3] ?? key;

/** The series of the buoy by name; none for whom the source is not opened. */
export function useBuoy() {
  return useQuery({
    queryKey: ['buoy'],
    queryFn: async () => {
      const page = await unwrap(api.GET('/api/v1/series', { params: { query: { source: SOURCE, limit: 100 } } }));
      return new Map(page.items.map((s) => [nameOf(s.key), s]));
    },
    staleTime: 300_000,
    refetchInterval: 600_000, // a page left open learns of the new values
  });
}
export type Buoy = NonNullable<ReturnType<typeof useBuoy>['data']>;

export function useReadings(buoy: Buoy) {
  const used = [...buoy].filter(([name]) => !/^current_._2[012]m/.test(name));
  const newest = useLatestOf(used.map(([, s]) => s.series_id));
  const arso = useQuery({
    queryKey: ['buoy-arso'],
    queryFn: () => unwrap(api.GET('/api/v1/series/by-key', { params: { query: { key: ARSO_SURFACE } } })),
    refetchInterval: 300_000,
    retry: retryRefused,
  });
  const readings = new Map<string, Reading>();
  /** Parts whose newest value came flagged as invalid, by its time: the API gives no number for it. */
  const unusable = new Map<string, string>();
  for (const s of newest.data?.items ?? []) {
    const name = nameOf(s.key);
    if (s.latest && s.latest.value == null) unusable.set(name, s.latest.ts);
    if (s.latest?.value != null)
      readings.set(name, { value: s.latest.value, ts: s.latest.ts, by: 'NIB', broken: !possible(name, s.latest.value) });
  }
  const theirs = arso.data?.latest;
  const ours = readings.get('sea_temp_3m_c');
  if (theirs?.value != null && (!ours || theirs.ts > ours.ts) && possible('sea_temp_3m_c', theirs.value))
    readings.set('sea_temp_3m_c', { value: theirs.value, ts: theirs.ts, by: 'ARSO', broken: false });
  return {
    query: newest,
    readings,
    unusable,
    credits: [...(newest.data?.attribution ?? []), ...(arso.data?.attribution ?? [])],
  };
}

/** Several series of the buoy over a range, by name. */
export function useValues(buoy: Buoy, names: string[], range: { start: string; end?: string }, resolution: 'raw' | '1d') {
  const ids = names.flatMap((n) => buoy.get(n)?.series_id ?? []);
  return useQuery({
    queryKey: ['buoy-values', ids, range.start, range.end, resolution],
    queryFn: async () => {
      const body = { series: ids, start: range.start, end: range.end, resolution, max_points: 2000 };
      const d = await unwrap(api.POST('/api/v1/data/query', { body }));
      const by = new Map(d.series.map((s) => [s.series_id, s]));
      const rows = new Map<string, Row>();
      for (const n of names) {
        const row = by.get(buoy.get(n)?.series_id ?? -1);
        if (row?.ts.length) rows.set(n, row);
      }
      return { rows, attribution: d.attribution };
    },
    enabled: ids.length > 0,
    staleTime: 600_000,
    refetchInterval: 3_600_000,
    placeholderData: keepPreviousData, // when the range moves on with a new value, the picture stays
  });
}

/** The parts of the buoy that stopped at different times; the last moment that all of them have. */
const PARTS = ['sea_temp_3m_c', 'sea_temp_bottom_c', 'salinity_3m_psu', 'wind_speed_ms', 'wave_height_mean_m', 'current_e_2m_cms'];
export function lastWhole(buoy: Buoy): string | null {
  const ends = PARTS.map((n) => buoy.get(n)?.last_ts);
  return ends.every((e) => e != null) ? new Date(Math.min(...ends.map((e) => Date.parse(e!)))).toISOString() : null;
}

/** Every value of the buoy at one moment. */
export function useMoment(buoy: Buoy, at: string | null) {
  const names = [...buoy.keys()].filter((name) => !/^current_._2[012]m/.test(name));
  const t = at ? Date.parse(at) : 0;
  const range = { start: new Date(t).toISOString(), end: new Date(t + 1000).toISOString() };
  return useValues(buoy, at ? names.slice(0, 50) : [], range, 'raw');
}
/** An answer over one moment as readings by name. */
export const readingsOf = (rows: Map<string, Row>): Map<string, Reading> =>
  new Map(
    [...rows].flatMap(([name, r]): [string, Reading][] => {
      const value = r.value.at(-1);
      return value == null ? [] : [[name, { value, ts: r.ts.at(-1)!, by: 'NIB', broken: !possible(name, value) }]];
    }),
  );

/** Values come a day late at most: what is older than a week has ended. */
const ENDED = 7 * DAY;
/** The newest values, and since when there is none of the parts that ended. */
export function sortOut(newest: Map<string, Reading>, now: number): { fresh: Map<string, Reading>; ended: Map<string, string> } {
  const old = (r: Reading) => now - Date.parse(r.ts) > ENDED;
  return {
    fresh: new Map([...newest].filter(([, r]) => !old(r))),
    ended: new Map([...newest].filter(([, r]) => old(r)).map(([name, r]) => [name, r.ts])),
  };
}

/** Daily values since the first day: the year and the layers read the same answer. */
export const SINCE = '2008-01-01T00:00:00Z';
export const useSea = (buoy: Buoy) =>
  useValues(buoy, ['sea_temp_3m_c', 'sea_temp_bottom_c', 'dissolved_oxygen_mgl'], { start: SINCE }, '1d');

/** The range of `days` that ends with the last value of a series. */
export function lastDays(buoy: Buoy, name: string, days: number): { start: string; end: string } | null {
  const last = buoy.get(name)?.last_ts;
  if (!last) return null;
  const end = Date.parse(last);
  return { start: new Date(end - days * DAY).toISOString(), end: new Date(end + 1000).toISOString() };
}

// ------------------------------------------------------------------ sums, all without React
/** A current from its parts east and north: how fast, and the direction it flows to (0 is north). */
export function flow(east: number, north: number): { speed: number; to: number } {
  return { speed: Math.hypot(east, north), to: ((Math.atan2(east, north) * 180) / Math.PI + 360) % 360 };
}

/** The place in a list of eight points of the compass, north first. */
export const point = (deg: number) => Math.round((((deg % 360) + 360) % 360) / 45) % 8;

/** Beaufort's number of a mean wind in m/s. */
export const beaufort = (ms: number) =>
  [0.3, 1.6, 3.4, 5.5, 8, 10.8, 13.9, 17.2, 20.8, 24.5, 28.5, 32.7].filter((from) => ms >= from).length;

/** The day in a leap year, 0 to 365: the same date has the same number in every year. */
export function slotOf(ts: string): number {
  return Math.round((Date.UTC(2024, Number(ts.slice(5, 7)) - 1, Number(ts.slice(8, 10))) - Date.UTC(2024, 0, 1)) / DAY);
}

const middle = (sorted: number[]) => {
  const n = sorted.length;
  return n % 2 ? sorted[(n - 1) / 2]! : (sorted[n / 2 - 1]! + sorted[n / 2]!) / 2;
};

export interface Usual {
  low: number;
  high: number;
  middle: number;
  /** Years with a value near this date. */
  years: number;
}
/** For each date what the other years had within three days of it; null where there are none. */
export function usual(row: Row, without: string): (Usual | null)[] {
  const slots: { v: number; year: string }[][] = Array.from({ length: 366 }, () => []);
  row.ts.forEach((ts, i) => {
    const v = row.value[i];
    if (v != null && ts.slice(0, 4) !== without) slots[slotOf(ts)]!.push({ v, year: ts.slice(0, 4) });
  });
  return slots.map((_, at) => {
    const near = [-3, -2, -1, 0, 1, 2, 3].flatMap((d) => slots[(at + d + 366) % 366]!);
    if (!near.length) return null;
    const sorted = near.map((x) => x.v).sort((a, b) => a - b);
    return {
      low: sorted[0]!,
      high: sorted.at(-1)!,
      middle: middle(sorted),
      years: new Set(near.map((x) => x.year)).size,
    };
  });
}
/** Fewer years than this say nothing about what is usual. */
export const YEARS_MIN = 5;

/** Surface minus bottom on the days that have both. */
export function layering(top: Row | undefined, bottom: Row | undefined): { ts: string; top: number; bottom: number; by: number }[] {
  if (!top || !bottom) return [];
  const below = new Map(bottom.ts.map((ts, i) => [ts, bottom.value[i]]));
  return top.ts.flatMap((ts, i) => {
    const a = top.value[i];
    const b = below.get(ts);
    return a == null || b == null ? [] : [{ ts, top: a, bottom: b, by: a - b }];
  });
}

export interface Storm {
  ts: string;
  wave: number;
  wind: number;
}
/** The wind in m/s that a metre of the highest wave needs at the least. In the true storms of 2008 to 2026 it was 4 to 6;
 *  the six highest readings of all, up to 8.6 m, came in a breeze of 2 to 4 m/s and are faults of the sensor. */
const WIND_PER_METRE = 3;
/** The days with the highest waves, one for each storm; those with too little wind for such a wave are counted apart. */
export function storms(waves: Row | undefined, winds: Row | undefined, top: number): { storms: Storm[]; doubtful: Storm[] } {
  const windOf = new Map(winds?.ts.map((ts, i) => [ts, winds.max?.[i] ?? 0]));
  const days = (waves?.ts ?? [])
    .flatMap((ts, i) => {
      const wave = waves!.max?.[i];
      return wave == null || wave < 2 ? [] : [{ ts, wave, wind: windOf.get(ts) ?? 0 }];
    })
    .sort((a, b) => b.wave - a.wave);
  const tooCalm = (d: Storm) => d.wind < d.wave * WIND_PER_METRE;
  const found: Storm[] = [];
  for (const day of days)
    if (found.length < top && !tooCalm(day) && found.every((s) => Math.abs(Date.parse(s.ts) - Date.parse(day.ts)) > 3 * DAY))
      found.push(day);
  return { storms: found, doubtful: days.filter(tooCalm) };
}

export const SECTORS = 16;
/** How often it came from each of 16 directions, by class: shares of all values that have both. */
export function rose(size: Row | undefined, from: Row | undefined, edges: number[]): { shares: number[][]; n: number } {
  const shares = Array.from({ length: SECTORS }, () => Array.from({ length: edges.length + 1 }, () => 0));
  const deg = new Map(from?.ts.map((ts, i) => [ts, from.value[i]]));
  let n = 0;
  size?.ts.forEach((ts, i) => {
    const v = size.value[i];
    const d = deg.get(ts);
    if (v == null || d == null || d > 360 || d < 0) return; // 655.35 is NIB's "no direction"
    n += 1;
    shares[Math.round(d / (360 / SECTORS)) % SECTORS]![edges.filter((e) => v >= e).length]! += 1;
  });
  return { shares: shares.map((s) => s.map((c) => (n ? c / n : 0))), n };
}

export interface Column {
  at: number;
  /** One for each of DEPTHS; null where the hour has no value. */
  flows: ({ speed: number; to: number; east: number; north: number } | null)[];
}
/** The currents by hours: the parts are averaged, never the directions. */
export function columns(rows: Map<string, Row>, stepMs = 3_600_000): Column[] {
  const sums = new Map<number, { e: number; n: number; k: number }[]>();
  DEPTHS.forEach((depth, i) => {
    const e = rows.get(`current_e_${depth}m_cms`);
    const n = rows.get(`current_n_${depth}m_cms`);
    if (!e || !n) return;
    const north = new Map(n.ts.map((ts, j) => [ts, n.value[j]]));
    e.ts.forEach((ts, j) => {
      const a = e.value[j];
      const b = north.get(ts);
      if (a == null || b == null) return;
      const at = Math.floor(Date.parse(ts) / stepMs) * stepMs;
      if (!sums.has(at)) sums.set(at, DEPTHS.map(() => ({ e: 0, n: 0, k: 0 })));
      const cell = sums.get(at)![i]!;
      cell.e += a;
      cell.n += b;
      cell.k += 1;
    });
  });
  return [...sums]
    .sort(([a], [b]) => a - b)
    .map(([at, cells]) => ({
      at,
      flows: cells.map((c) => (c.k ? { ...flow(c.e / c.k, c.n / c.k), east: c.e / c.k, north: c.n / c.k } : null)),
    }));
}
/** The mean current of some depths: of the parts again. */
export function meanFlow(flows: Column['flows']): { speed: number; to: number } | null {
  const have = flows.filter((f) => f !== null);
  if (!have.length) return null;
  const mean = (k: 'east' | 'north') => have.reduce((s, f) => s + f[k], 0) / have.length;
  return flow(mean('east'), mean('north'));
}
