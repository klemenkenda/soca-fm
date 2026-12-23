// The snow at Kredarica day by day since 1955. A winter runs from August to July and is named by the year it begins in.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';
import { retryRefused } from '../../api/refused';
import { choice, DAY, Days, slotOf } from '../through/days';

export type Record3 = Schemas['SeriesDays'];
const KEY = 'arso:meteo:daily:1890:';
/** Depth in the morning, new snow of the 24 hours before, mean temperature of the day. */
export const KEYS = [`${KEY}sneg_skupni`, `${KEY}sneg_novi`, `${KEY}t2m_klima`] as const;
/** The month a winter begins with: August, 0 for January. */
export const BEGINS = 7;
/** Winters that lack more days than this are drawn, but not ranked. */
const MOST_MISSING = 60;

export function useSnow() {
  return useQuery({
    queryKey: ['snow-days'],
    queryFn: async () => new Snow(await unwrap(api.GET('/api/v1/series/days', { params: { query: { key: [...KEYS] } } }))),
    staleTime: 600_000,
  });
}

const LIVE = 'arso:obs:KREDA-ICA:t';
/** The time of the last live temperature, if the station has been silent for more than a day; null if it reports. */
export function useSilentSince(now: number): string | null {
  const live = useQuery({
    queryKey: ['snow-live'],
    queryFn: () => unwrap(api.GET('/api/v1/series/by-key', { params: { query: { key: LIVE } } })),
    staleTime: 600_000,
    retry: retryRefused,
  });
  const ts = live.data?.latest?.ts;
  return ts && now - Date.parse(ts) > DAY ? ts : null;
}

export interface Winter {
  /** The year it begins in. */
  year: number;
  from: number;
  to: number;
  /** cm, and the first day it was as deep. */
  deepest: number;
  on: number;
  /** All new snow, cm. */
  fresh: number;
  /** The longest time without a day free of snow. */
  cover: { from: number; to: number; days: number };
  /** Whether it is over and known well enough to stand beside the others. */
  whole: boolean;
}

export class Snow extends Days {
  readonly raw: Record3;
  readonly fresh: readonly (number | null | undefined)[];
  readonly mean: readonly (number | null | undefined)[];
  readonly winters: Winter[];

  constructor(raw: Record3) {
    const of = (key: string) => raw.series.find((s) => s.key === key)?.values ?? [];
    const depth = [...of(KEYS[0])];
    // the other series may go on for some days without a depth
    while (depth.length && depth.at(-1) == null) depth.pop();
    super(raw.first, depth);
    this.raw = raw;
    this.fresh = of(KEYS[1]);
    this.mean = of(KEYS[2]);
    this.winters = this.count();
  }
  get entity(): number | null {
    return this.raw.series.find((s) => s.key === KEYS[0])?.entity_id ?? null;
  }
  winterOf(i: number): number {
    const d = this.date(i);
    return d.getUTCFullYear() - (d.getUTCMonth() < BEGINS ? 1 : 0);
  }
  private count(): Winter[] {
    const out = [];
    for (let year = this.winterOf(0); year <= this.winterOf(this.today); year++) {
      const [start, stop] = [this.indexOf(Date.UTC(year, BEGINS, 1)), this.indexOf(Date.UTC(year + 1, BEGINS, 1)) - 1];
      const w: Winter = { year, from: Math.max(0, start), to: Math.min(this.today, stop), deepest: 0, on: Math.max(0, start), fresh: 0, cover: { from: 0, to: 0, days: 0 }, whole: false };
      let [known, since] = [0, -1];
      for (let i = w.from; i <= w.to; i++) {
        const v = this.value(i);
        w.fresh += this.fresh[i] ?? 0;
        if (v !== null) known++;
        if (v !== null && v > w.deepest) [w.deepest, w.on] = [v, i];
        since = !v ? -1 : since < 0 ? i : since;
        if (since >= 0 && i - since + 1 > w.cover.days) w.cover = { from: since, to: i, days: i - since + 1 };
      }
      w.whole = this.today >= stop && stop - start + 1 - known <= MOST_MISSING;
      out.push(w);
    }
    return out;
  }
  get ranked(): Winter[] {
    return this.winters.filter((w) => w.whole);
  }
}

/** The place of a date in a winter, 1 August first. */
export const winterSlot = (d: Date) => (slotOf(d) - slotOf(new Date(Date.UTC(2024, BEGINS, 1))) + 366) % 366;
/** And back: the date at a place, in the year 2024. */
export const dateAt = (slot: number) => new Date(Date.UTC(2024, 0, 1 + ((slot + slotOf(new Date(Date.UTC(2024, BEGINS, 1)))) % 366)));

/** The mean of the winters that began in these years; null unless all of them are known. */
export function meanOf(snow: Snow, from: number, to: number, what: (w: Winter) => number): number | null {
  const some = snow.ranked.filter((w) => w.year >= from && w.year <= to);
  return some.length === to - from + 1 ? some.reduce((sum, w) => sum + what(w), 0) / some.length : null;
}

export const { choose, useChosen, useFollowing } = choice();
