// The rivers of a municipality as its gauges tell them: all of them, each on its river. Which gauge stands above which is known from the travel times of
// high water (`/rivers/travel-times`): the pairs whose lower gauge lies in the municipality, so also what is on its way there.
import { useQueries, useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../../api/client';

export type Pair = Schemas['TravelTime'];
export type Gauge = Schemas['Gauge'];
export type GaugeThere = Schemas['GaugeThere'];
type Chart = Schemas['SeriesChart'];
const HOUR = 3_600_000;
const DAY = 24 * HOUR;
/** The curves go back so far. */
export const BACK_DAYS = 7;
/** An older reading says nothing about now. */
const OLD_MS = 3 * HOUR;

/** A stretch without a confluence between its gauges, from the upper to the lower one. */
export interface Reach {
  gauges: Gauge[];
  /** Between each gauge and the next one of the stretch. */
  between: Pair[];
  /** From its last gauge to the first below the confluence; null for the lowest stretch. */
  on: Pair | null;
}

/** The stretches, those above a confluence before the one below it. */
export function reachesOf(pairs: Pair[]): Reach[] {
  const above = new Map<number, Pair[]>();
  for (const p of pairs) above.set(p.to_gauge.entity_id, [...(above.get(p.to_gauge.entity_id) ?? []), p]);
  const upper = new Set(pairs.map((p) => p.from_gauge.entity_id));
  const lowest = [...new Map(pairs.filter((p) => !upper.has(p.to_gauge.entity_id)).map((p) => [p.to_gauge.entity_id, p.to_gauge])).values()];
  const seen = new Set<number>(); // pairs in a ring would never end
  const from = (last: Gauge, on: Pair | null): Reach[] => {
    const reach: Reach = { gauges: [last], between: [], on };
    seen.add(last.entity_id);
    for (;;) {
      const next = (above.get(reach.gauges[0]!.entity_id) ?? []).filter((p) => !seen.has(p.from_gauge.entity_id));
      if (next.length !== 1) return [...next.flatMap((p) => from(p.from_gauge, p)), reach];
      reach.gauges.unshift(next[0]!.from_gauge);
      reach.between.unshift(next[0]!);
      seen.add(next[0]!.from_gauge.entity_id);
    }
  };
  return lowest.flatMap((g) => from(g, null));
}

/** The gauges in the municipality of which no travel time is known: how they stand to the others is not known either. */
export const apartOf = (pairs: Pair[], there: GaugeThere[]): GaugeThere[] => there.filter((g) => !pairs.some((p) => p.from_gauge.entity_id === g.entity_id || p.to_gauge.entity_id === g.entity_id));

/** The gauges in the municipality, each once. Those with a pair are the lower ends of the pairs. */
export const ownOf = (pairs: Pair[], there: GaugeThere[]): Gauge[] => [...new Map([...pairs.map((p) => p.to_gauge), ...there].map((g) => [g.entity_id, g])).values()];

export const newestOf = (gauge: Gauge, quantity: 'discharge' | 'water_level') => gauge.newest.find((v) => v.quantity === quantity);
export const isOld = (ts: string, now: number) => now - Date.parse(ts) > OLD_MS;
/** What comes from files handed over now and then is never the state of now, however new it is. */
export const fromFile = (v: Gauge['newest'][number]) => v.live === false;
export const isNow = (v: Gauge['newest'][number], now: number) => !fromFile(v) && !isOld(v.ts, now);

/** The gauges by their river, in the order in which the rivers come; one whose river is not known stands alone. */
export function byRiver(gauges: GaugeThere[]): GaugeThere[][] {
  const groups = new Map<string | number, GaugeThere[]>();
  for (const g of gauges) groups.set(g.river ?? g.entity_id, [...(groups.get(g.river ?? g.entity_id) ?? []), g]);
  return [...groups.values()];
}

/** How near a flow is to the first high-water level, as a share of it; null where the gauge has none. */
export function shareOf(value: number, rules: Schemas['SeriesRule'][]): number | null {
  const first = levelsOf(rules)[0]?.value;
  return first ? value / first : null;
}

/** How many of ARSO's high-water levels a flow has reached; null where none are known for the gauge. */
export function reached(value: number, rules: Schemas['SeriesRule'][]): number | null {
  const levels = rules.filter((r) => r.rule.startsWith('high_water_')).map((r) => r.value);
  return levels.length > 0 ? levels.filter((v) => value >= v).length : null;
}
export const levelsOf = (rules: Schemas['SeriesRule'][]) => rules.filter((r) => r.rule.startsWith('high_water_')).sort((a, b) => a.value - b.value);

export type Trend = 'rising' | 'falling' | 'steady';
/** Against three hours before; a tenth more or less, and at least 0.1 m³/s, is a change. */
export function trendOf(ts: string[], value: (number | null)[]): Trend | null {
  const last = value.findLastIndex((v) => v != null);
  if (last < 0) return null;
  const at = Date.parse(ts[last]!) - 3 * HOUR;
  const before = ts.findLastIndex((x, i) => value[i] != null && Date.parse(x) <= at);
  if (before < 0 || at - Date.parse(ts[before]!) > 2 * HOUR) return null;
  const change = value[last]! - value[before]!;
  if (Math.abs(change) < Math.max(0.1, 0.1 * value[before]!)) return 'steady';
  return change > 0 ? 'rising' : 'falling';
}

export interface Ahead {
  value: number;
  high: number;
  at: string;
  /** The forecast ends there: the river may rise on. */
  ends: boolean;
}
/** So near to its end a highest value is not a peak that has passed. */
export const atEnd = (at: string, end: string) => Date.parse(end) - Date.parse(at) <= 3 * HOUR;
/** Where the middle course of the forecast is highest after the last reading, with the upper edge of its band there. */
export function peakAhead(chart: Chart, now: number): Ahead | null {
  const run = chart.forecast;
  const last = chart.data.ts.at(-1);
  if (!run || !last || now - Date.parse(run.issue_time) > DAY) return null;
  let top: Ahead | null = null;
  for (const v of run.values) if (Date.parse(v.ts) > Math.max(now, Date.parse(last)) && v.p50 != null && (!top || v.p50 > top.value)) top = { value: v.p50, high: v.p90 ?? v.p50, at: v.ts, ends: atEnd(v.ts, run.values.at(-1)!.ts) };
  return top;
}

export interface High {
  day: string;
  value: number;
}
/** The highest days of a record, one for each high water: days closer than ten to a higher one belong to it. */
export function highWaters(first: string, values: (number | null)[], count: number): High[] {
  const start = Date.parse(first);
  const order = values.flatMap((v, i) => (v == null ? [] : [i])).sort((a, b) => values[b]! - values[a]!);
  const found: number[] = [];
  for (const i of order) {
    if (found.length === count) break;
    if (found.every((j) => Math.abs(i - j) > 10)) found.push(i);
  }
  return found.map((i) => ({ day: new Date(start + i * DAY).toISOString(), value: values[i]! }));
}

/** The nearest value to an instant, not farther than an hour and a half. */
export function valueAt(ts: string[], value: (number | null)[], at: number): number | null {
  let best: number | null = null;
  let far = 1.5 * HOUR;
  ts.forEach((x, i) => {
    const d = Math.abs(Date.parse(x) - at);
    if (value[i] != null && d <= far) [best, far] = [value[i]!, d];
  });
  return best;
}

export function useTravel(...municipality: number[]) {
  return useQuery({
    queryKey: ['travel-times', ...municipality],
    queryFn: () => unwrap(api.GET('/api/v1/rivers/travel-times', { params: { query: { municipality } } })),
    enabled: municipality.length > 0,
    staleTime: 60_000,
    refetchInterval: 300_000,
  });
}

/** The course of the flow at each gauge, with ARSO's levels and our forecast, by the gauge's id. */
export function useFlows(gauges: Gauge[], lang: string) {
  const asked = gauges.flatMap((g) => {
    const id = newestOf(g, 'discharge')?.series_id;
    return id === undefined ? [] : [{ gauge: g.entity_id, id }];
  });
  return useQueries({
    queries: asked.map(({ id }) => ({
      queryKey: ['series-chart', id, BACK_DAYS, lang, 1500],
      queryFn: () =>
        unwrap(api.GET('/api/v1/series/{series_id}/chart', { params: { path: { series_id: id }, query: { days: BACK_DAYS, max_points: 1500, lang: lang === 'sl' ? ('sl' as const) : ('en' as const) } } })),
      staleTime: 60_000,
      refetchInterval: 300_000,
    })),
    combine: (all) => ({
      of: new Map(all.flatMap((x, i) => (x.data ? [[asked[i]!.gauge, x.data] as const] : []))),
      isPending: all.some((x) => x.isPending),
      isError: all.some((x) => x.isError),
    }),
  });
}

/** What does not change from hour to hour: the river that a gauge stands on, and its series of whole days. */
export function usePlaces(gauges: Gauge[]) {
  return useQueries({
    queries: gauges.map((g) => ({
      queryKey: ['gauge-place', g.entity_id],
      queryFn: () => unwrap(api.GET('/api/v1/entities/{entity_id}', { params: { path: { entity_id: g.entity_id } } })),
      staleTime: Infinity,
    })),
    combine: (all) => new Map(all.flatMap((x, i) => (x.data ? [[gauges[i]!.entity_id, placeOf(x.data)] as const] : []))),
  });
}

export interface Place {
  river: string | null;
  lon: number | null;
  lat: number | null;
  /** The key of the flow's means of whole days. */
  days: string | null;
}
export function placeOf(e: Schemas['EntityDetail']): Place {
  const water = (e.attrs as Record<string, unknown>).water_body;
  const days = e.series.find((s) => s.quantity === 'discharge' && s.statistic === 'mean' && s.period_s === 86_400);
  return { river: typeof water === 'string' ? water : null, lon: e.lon ?? null, lat: e.lat ?? null, days: days?.key ?? null };
}

export function useDays(key: string | null) {
  return useQuery({
    queryKey: ['flow-days', key],
    enabled: key !== null,
    queryFn: () => unwrap(api.GET('/api/v1/series/days', { params: { query: { key: [key!] } } })),
    staleTime: Infinity,
  });
}
