// What is measured in the municipality now, by place, as the map of the first page and that of the board show it.
import { useQueries, useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { api, unwrap, type Schemas } from '../../api/client';
import { useQuantities } from '../../api/queries';
import { impossible } from '../../components/possible';
import { SEVERITY_COLOUR } from '../../components/board/official';
import { useNow } from '../../hooks';
import { useOrgSensors, type OrgStation } from '../api';
import { useOrg, type Org } from '../context';
import { fromFile, onlyFiles } from '../files';

const HOUR = 3_600_000;
/** A value older than this is not "now". */
export const OLD_S = 6 * 3600;
/** Whether water rises is told from these hours, and from this much: less is the last digit of the gauge. */
const TREND_H = 3;
const ENOUGH: Record<string, (from: number) => number> = { water_level: () => 3, discharge: (from) => Math.max(0.1, 0.12 * Math.abs(from)) };

export type Way = 'up' | 'down' | 'still';
export interface Value {
  quantity: string;
  series_id: number;
  value: number;
  unit: string | null;
  ts: string;
  source?: string;
}
export type Kind = 'gauge' | 'water' | 'air' | 'weather' | 'road' | 'ground' | 'other';
export interface Place {
  id: number;
  name: string;
  lon: number;
  lat: number;
  kind: Kind;
  values: Value[];
  silent: boolean;
  /** its values are from files: told with their date, and `silent` for all that asks how it is now */
  file?: boolean;
  /** it lies in the municipality itself, not beside it */
  own: boolean;
  /** it lies above the municipality */
  above: Schemas['TravelTime'] | null;
}

/** What a place is on the map by what it sends, in this order; the first that fits. */
const KINDS: [Kind, string[]][] = [
  ['gauge', ['discharge', 'water_level']],
  ['water', ['water_oxygen', 'water_temperature', 'water_ph']],
  ['road', ['traffic_flow', 'vehicle_speed']],
  ['air', ['pm10', 'pm2_5']],
  ['weather', ['air_temperature', 'precipitation', 'wind_speed']],
];

/** What a city has at every corner, by the type of the place: on the board one line tells it, marks of it would cover the map. */
export const AT_CORNERS: Record<string, 'bikes' | 'fuel' | 'parking' | 'charging'> = { bike_station: 'bikes', fuel_station: 'fuel', car_park: 'parking', charging_site: 'charging' };
/** A litre of fuel is never this cheap: such a price stands for one that was not reported. */
const NO_PRICE = 0.5;

/** The free bicycles and parking spaces of the municipality together, and what diesel costs there; null where nothing tells it. */
export function cornersOf(stations: OrgStation[], own: number): { bikes: number | null; spaces: number | null; diesel: [number, number] | null } {
  const values = (type: string, fits: (s: OrgStation['series'][number]) => boolean) =>
    stations.flatMap((p) => (p.type !== type || p.municipality_id !== own ? [] : p.series.flatMap((s) => (fits(s) && s.last_value != null && s.state !== 'off' && s.state !== 'silent' ? [s.last_value] : []))));
  const sum = (list: number[]) => (list.length > 0 ? list.reduce((a, b) => a + b, 0) : null);
  const prices = values('fuel_station', (s) => s.variable === 'price_dizel').filter((v) => v > NO_PRICE);
  return {
    bikes: sum(values('bike_station', (s) => s.quantity === 'bikes_available')),
    spaces: sum(values('car_park', (s) => s.quantity === 'vacant_spaces')),
    diesel: prices.length > 0 ? [Math.min(...prices), Math.max(...prices)] : null,
  };
}

/** The last values of a place that has them from files only, however old they are. */
export const filedOf = (station: OrgStation): Value[] =>
  station.series.flatMap((s) => (s.quantity && s.last_value != null ? [{ quantity: s.quantity, series_id: s.series_id, value: s.last_value, unit: s.unit ?? null, ts: s.last_ts, source: s.source }] : []));

/** The newest value of each quantity; of several series of one, such as the two directions of a road, `join` tells what they are together. */
export function valuesOf(station: OrgStation, now: number, bad: (value: number, unit: string | null, quantity: string) => boolean): Value[] {
  const by = new Map<string, Value[]>();
  for (const s of station.series) {
    if (!s.quantity || s.last_value == null || s.state === 'off' || s.variable === 'noise_night') continue;
    if (s.quantity === 'vehicle_speed' && s.last_value <= 0) continue; // a counter without vehicles says 0 km/h: no speed, as on the dashboard of traffic
    if (now - Date.parse(s.last_ts) > Math.max(OLD_S, 2 * (s.interval_s ?? 0)) * 1000 || bad(s.last_value, s.unit ?? null, s.quantity)) continue;
    by.set(s.quantity, [...(by.get(s.quantity) ?? []), { quantity: s.quantity, series_id: s.series_id, value: s.last_value, unit: s.unit ?? null, ts: s.last_ts, source: s.source }]);
  }
  return [...by.values()].map((list) => {
    const newest = list.reduce((a, b) => (Date.parse(b.ts) > Date.parse(a.ts) ? b : a));
    if (newest.quantity === 'traffic_flow') return { ...newest, value: list.reduce((a, v) => a + v.value, 0) };
    if (newest.quantity === 'vehicle_speed') return { ...newest, value: list.reduce((a, v) => a + v.value, 0) / list.length };
    return newest;
  });
}

export function kindOf(station: Pick<OrgStation, 'kind' | 'series'>): Kind {
  if (station.kind === 'groundwater') return 'ground';
  const sent = new Set(station.series.filter((s) => s.state !== 'off' || fromFile(s)).map((s) => s.quantity));
  return KINDS.find(([, quantities]) => quantities.some((q) => sent.has(q)))?.[0] ?? 'other';
}

/** The way of the water: the newest value against that of three hours before. Null when it cannot be told. */
export function wayOf(quantity: string, ts: string[], value: (number | null)[]): Way | null {
  const points = ts.flatMap((at, i) => (value[i] == null ? [] : [{ at: Date.parse(at), v: value[i] }]));
  const last = points.at(-1);
  if (!last) return null;
  const before = points.filter((p) => last.at - p.at >= (TREND_H - 1) * HOUR).at(-1);
  if (!before) return null;
  const by = last.v - before.v;
  return Math.abs(by) < (ENOUGH[quantity]?.(before.v) ?? Infinity) ? 'still' : by > 0 ? 'up' : 'down';
}

export function useTravelTimes(org: Org) {
  const id = org.municipality.entity_id;
  return useQuery({
    queryKey: ['travel-times', id],
    queryFn: () => unwrap(api.GET('/api/v1/rivers/travel-times', { params: { query: { municipality: [id] } } })),
    refetchInterval: 300_000,
  });
}

/** Every place with what it sends now, and the gauges above the municipality. */
export function usePlaces() {
  const { i18n } = useTranslation();
  const org = useOrg();
  const minute = Math.floor(useNow() / 60_000) * 60_000;
  const quantities = useQuantities(i18n.language);
  const sensors = useOrgSensors(org.slug, org.neighbours.length > 0 ? 'around' : 'own');
  const travel = useTravelTimes(org);
  const above = travel.data?.items;
  const where = useQueries({
    queries: [...new Set((above ?? []).map((p) => p.from_gauge.entity_id))].map((id) => ({
      queryKey: ['entity', id, i18n.language],
      queryFn: () => unwrap(api.GET('/api/v1/entities/{entity_id}', { params: { path: { entity_id: id } } })),
      staleTime: Infinity,
    })),
    combine: (all) => all.flatMap((q) => (q.data ? [q.data] : [])),
  });
  const places = useMemo(() => {
    const bad = (value: number, unit: string | null, q: string) => impossible(value, unit, quantities.data?.get(q));
    const all = sensors.data?.stations ?? [];
    const known = new Set(all.map((s) => s.entity_id));
    const pairOf = (id: number) => {
      const pairs = (above ?? []).filter((p) => p.from_gauge.entity_id === id);
      return pairs.find((p) => known.has(p.to_gauge.entity_id)) ?? pairs[0] ?? null;
    };
    const own = all.flatMap((s): Place[] => {
      const file = onlyFiles(s);
      if ((s.state === 'off' && !file) || s.type in AT_CORNERS) return [];
      const values = file ? filedOf(s).filter((v) => !bad(v.value, v.unit, v.quantity)) : valuesOf(s, minute, bad);
      if (s.lon == null || s.lat == null) return []; // only its municipality is known
      return [{ id: s.entity_id, name: s.name, lon: s.lon, lat: s.lat, kind: kindOf(s), values, silent: file || s.state === 'silent' || values.length === 0, file, own: s.municipality_id === org.municipality.entity_id, above: s.municipality_id === org.municipality.entity_id ? null : pairOf(s.entity_id) }];
    });
    const have = new Set(own.map((p) => p.id));
    const higher = where.flatMap((e): Place[] => {
      const pair = pairOf(e.entity_id);
      if (!pair || have.has(e.entity_id) || e.lon == null || e.lat == null) return [];
      const values = pair.from_gauge.newest
        .filter((v) => minute - Date.parse(v.ts) <= OLD_S * 1000)
        .map((v): Value => ({ quantity: v.quantity, series_id: v.series_id, value: v.value, unit: v.unit ?? null, ts: v.ts }));
      return [{ id: e.entity_id, name: e.name, lon: e.lon, lat: e.lat, kind: 'gauge', values, silent: values.length === 0, own: false, above: pair }];
    });
    return [...own, ...higher];
  }, [sensors.data, where, above, quantities.data, minute, org]);
  return { places, sensors, travel };
}

export interface Water {
  way: Way | null;
  /** how many of its high-water marks are passed; null where it has none */
  passed: number | null;
  /** the lowest of them, and of which series */
  first: { series_id: number; value: number } | null;
}

/** How high the water of each gauge is by the marks that are published for it, and which way it goes. */
export function useWaters(places: Place[]): Map<number, Water> {
  const { gauges, series } = useMemo(() => {
    const gauges = places.filter((p) => p.kind === 'gauge' && !p.file);
    return { gauges, series: gauges.flatMap((p) => p.values.filter((v) => v.quantity === 'discharge' || v.quantity === 'water_level')) };
  }, [places]);
  // one answer for all of them; no municipality with its neighbours comes near to 200
  const ids = series.map((v) => v.series_id).slice(0, 200);
  const now = useQuery({
    queryKey: ['rivers-now', ...ids],
    queryFn: () => unwrap(api.GET('/api/v1/rivers/now', { params: { query: { series_id: ids } } })),
    enabled: ids.length > 0,
    refetchInterval: 300_000,
    placeholderData: (before) => before,
  }).data;
  return useMemo(() => new Map(
    gauges.map((p): [number, Water] => {
      const mine = p.values.flatMap((v) => now?.items.filter((s) => s.series_id === v.series_id).map((s) => ({ v, s })) ?? []);
      const marks = mine.flatMap(({ v, s }) => s.marks.map((value) => ({ series_id: v.series_id, value, over: v.value >= value })));
      const ways = mine.flatMap(({ v, s }) => (s.ts && s.before_ts ? [{ q: v.quantity, way: wayOf(v.quantity, [s.before_ts, s.ts], [s.before_value, s.value]) }] : []));
      const way = ways.find((w) => w.q === 'water_level' && w.way)?.way ?? ways.find((w) => w.way)?.way ?? null;
      const first = marks.length > 0 ? marks.reduce((a, b) => (b.value < a.value ? b : a)) : null;
      return [p.id, { way, passed: marks.length > 0 ? marks.filter((m) => m.over).length : null, first }];
    }),
  ), [gauges, now]); // prettier-ignore
}

export const waterColour = (water: Water | undefined): string =>
  water?.passed == null ? 'var(--seq-5)' : water.passed === 0 ? 'var(--emerald)' : SEVERITY_COLOUR[Math.min(3, water.passed) as 1 | 2 | 3];
