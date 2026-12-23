// The weather in the picture: how much it snows, how much the sun shines, whether it thaws. All of it from measurements.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap } from '../../api/client';
import { retryRefused } from '../../api/refused';
import type { Usual } from '../through/days';
import { winterSlot, type Snow } from './data';

const KEY = 'arso:meteo:daily:1890:';
/** Hours of sunshine, cloud in %, highest temperature of the day. */
export const WEATHER = [`${KEY}trajanje_so`, `${KEY}oblacnost`, `${KEY}tmax`] as const;

export type Values = readonly (number | null | undefined)[];
export interface Measured {
  sunshine: Values;
  cloud: Values;
  warmest: Values;
}
export const NOTHING: Measured = { sunshine: [], cloud: [], warmest: [] };

/** For each day of the snow; the picture does not wait for it. */
export function useMeasured(snow: Snow): Measured {
  const days = useQuery({
    queryKey: ['snow-weather'],
    queryFn: () => unwrap(api.GET('/api/v1/series/days', { params: { query: { key: [...WEATHER] } } })),
    staleTime: 600_000,
    retry: retryRefused,
    select: (raw): Measured => {
      const by = snow.indexOf(raw.first);
      const of = (key: string): Values => {
        const values = raw.series.find((s) => s.key === key)?.values ?? [];
        return by > 0 ? [...Array<null>(by).fill(null), ...values] : values.slice(-by);
      };
      return { sunshine: of(WEATHER[0]), cloud: of(WEATHER[1]), warmest: of(WEATHER[2]) };
    },
  });
  return days.data ?? NOTHING;
}

/** Hours from sunrise to sunset at Kredarica, to some minutes. */
export function daylight(date: Date): number {
  const n = (date.getTime() - Date.UTC(date.getUTCFullYear(), 0, 1)) / 86_400_000;
  const tilt = -0.4093 * Math.cos((2 * Math.PI * (n + 10)) / 365.25);
  return (24 / Math.PI) * Math.acos(-Math.tan((46.38 * Math.PI) / 180) * Math.tan(tilt));
}

export interface Weather {
  /** cm */
  depth: number;
  /** 0 to 1: nothing falls, very much falls. */
  falling: number;
  /** 0 to 1: the share of the day with sunshine. */
  sun: number;
  /** 0 to 1: the snow gets less on days above zero. */
  thaw: number;
  /** 0 to 1: snow on the roof, from what fell in the last days; it slides and melts sooner than that on the ground. */
  roof: number;
  /** cm at the hut after which the mountain is drawn: fresh snow whitens its faces for some days. */
  peak: number;
  /** What is usual on this date, cm; where it is not known the scale stands empty. */
  low: number;
  middle: number;
  high: number;
}
export type Norms = readonly (Usual | null)[];

/** One day as it was. */
export function weatherOf(snow: Snow, m: Measured, norms: Norms, i: number): Weather {
  // at speed the same days are asked for again and again
  if (known.of[0] !== snow || known.of[1] !== m || known.of[2] !== norms) known = { of: [snow, m, norms], days: new Map() };
  let day = known.days.get(i);
  if (!day) known.days.set(i, (day = lookUp(snow, m, norms, i)));
  return day;
}
let known: { of: unknown[]; days: Map<number, Weather> } = { of: [], days: new Map() };

function lookUp(snow: Snow, m: Measured, norms: Norms, i: number): Weather {
  const depth = snow.value(i);
  const before = i > 0 ? snow.value(i - 1) : null;
  let fell = 0;
  for (let k = 0; k < 18 && k <= i; k++) fell += (snow.fresh[i - k] ?? 0) * Math.exp(-k / 6);
  const usual = norms[winterSlot(snow.date(i))];
  const [hours, cloud] = [m.sunshine[i], m.cloud[i]];
  return {
    depth: depth ?? 0,
    falling: 1 - Math.exp(-(snow.fresh[i] ?? 0) / 14),
    // the hills hide the first and the last sun
    sun: hours != null ? Math.min(1, hours / (daylight(snow.date(i)) * 0.85)) : cloud != null ? 1 - cloud / 100 : 0.3,
    thaw: depth !== null && before !== null && depth > 0 && depth < before && (m.warmest[i] ?? -1) > 0 ? 1 : 0,
    roof: depth ? Math.min(1, 0.6 * Math.min(1, depth / 300) + fell / 22) : 0,
    peak: depth ? depth + 5 * Math.min(30, fell) : 0,
    low: usual?.low ?? 0,
    middle: usual?.middle ?? 0,
    high: usual?.high ?? 0,
  };
}

/** The mean of the days around one: `near` days to each side for the depth, `far` for the light and the flakes. */
export function weatherAround(snow: Snow, m: Measured, norms: Norms, i: number, near: number, far: number): Weather {
  const mean = (reach: number, what: (w: Weather) => number) => {
    let [sum, all] = [0, 0];
    for (let k = -reach; k <= reach; k++) {
      if (i + k < 0 || i + k > snow.today || snow.value(i + k) === null) continue;
      const weight = reach + 1 - Math.abs(k);
      sum += weight * what(weatherOf(snow, m, norms, i + k));
      all += weight;
    }
    return all ? sum / all : 0;
  };
  const { low, middle, high } = weatherOf(snow, m, norms, i);
  const of = { low, middle, high };
  if (!far) return weatherOf(snow, m, norms, i);
  return { depth: mean(near, (w) => w.depth), falling: mean(far, (w) => w.falling), sun: mean(far, (w) => w.sun), thaw: mean(far, (w) => w.thaw), roof: mean(far, (w) => w.roof), peak: mean(near, (w) => w.peak), ...of };
}

/** Days to each side that are taken together while it plays, by its speed: only as many as go by in a blink. */
export const reach = (speed: number | null): [near: number, far: number] => (speed === null ? [0, 0] : [Math.round(speed / 24), Math.max(1, Math.round(speed / 5))]);
