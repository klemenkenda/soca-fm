// Lake Cerknica day by day: the level of its gauge since 1954, the curve that makes an area of it, and the days to come.
// The area is calculated by us from the level, never measured (D-143).
import { useQuery } from '@tanstack/react-query';
import { useSyncExternalStore } from 'react';

import { api, unwrap, type Schemas } from '../../api/client';

export type History = Schemas['WaterHistory'];
export const DAY = 86_400_000;
/** Lake Bohinj, the largest that is always there: 3.18 km² in the state water cadastre. */
export const BOHINJ = 3.18;

export function useHistory() {
  return useQuery({
    queryKey: ['lake-history'],
    // the client's types forget that a row of the curve has four numbers
    queryFn: async () => new Lake((await unwrap(api.GET('/api/v1/lakes/cerknica/history'))) as History),
    staleTime: 300_000,
    refetchInterval: 600_000,
  });
}

export interface Area {
  /** km² */
  area: number;
  low: number;
  high: number;
}
export interface Moment {
  index: number;
  date: Date;
  kind: 'past' | 'today' | 'future';
  /** cm; null where nothing was published. */
  level: number | null;
  /** What the level may be: only for days to come. */
  between: [number, number] | null;
  area: Area | null;
}

const known = ([low, area, high]: readonly (number | null)[]): Area | null =>
  low != null && area != null && high != null ? { low: low / 1e6, area: area / 1e6, high: high / 1e6 } : null;

export class Lake {
  readonly raw: History;
  readonly first: number;
  /** The index of the last day with a level: today, unless the gauge is silent. */
  readonly today: number;
  /** The index of the last day of all, forecast included. */
  readonly end: number;
  private readonly ahead = new Map<number, NonNullable<History['forecast']>['days'][number]>();

  constructor(raw: History) {
    this.raw = raw;
    this.first = Date.parse(`${raw.first}T00:00:00Z`);
    this.today = raw.levels.length - 1;
    for (const d of raw.forecast?.days ?? []) {
      const i = this.indexOf(d.day);
      if (i > this.today) this.ahead.set(i, d);
    }
    this.end = Math.max(this.today, ...this.ahead.keys());
  }
  indexOf(day: string | number): number {
    return Math.round(((typeof day === 'number' ? day : Date.parse(`${day}T00:00:00Z`)) - this.first) / DAY);
  }
  /** The index of the day the forecast was made, or today without one: what follows is counted from it. */
  get made(): number {
    const at = this.raw.forecast?.issued_at;
    return at ? this.indexOf(new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Ljubljana' }).format(new Date(at))) : this.today;
  }
  /** After this day rain is hardly foreseen, and the forecast much less certain. */
  get rainEnds(): number {
    return this.made + (this.raw.forecast?.rain_days ?? 0);
  }
  /** What the lake did in earlier years from a similar level: by day from the first after the forecast was made. */
  get courses(): { year: number; from: number; levels: (number | null)[] }[] {
    return (this.raw.forecast?.past ?? []).map((c) => ({ year: c.year, from: this.made + 1, levels: c.level_cm }));
  }
  date(i: number): Date {
    return new Date(this.first + i * DAY);
  }
  level(i: number): number | null {
    return this.ahead.get(i)?.level_cm[1] ?? this.raw.levels[i] ?? null;
  }
  /** The area at a level, by straight lines between the rows of the curve; none above the highest level seen from space. */
  areaAt(level: number | null): Area | null {
    if (level === null || level > this.raw.top_cm) return null;
    const c = this.raw.curve;
    let k = 1;
    while (k < c.length - 1 && c[k]![0] < level) k++;
    const [a, b] = [c[k - 1]!, c[k]!];
    const f = Math.min(1, Math.max(0, (level - a[0]) / (b[0] - a[0])));
    const at = (n: 1 | 2 | 3) => (a[n] + (b[n] - a[n]) * f) / 100;
    return { area: at(1), low: at(2), high: at(3) };
  }
  at(i: number): Moment {
    const ahead = this.ahead.get(i);
    const now = i === this.today && this.raw.level_cm != null;
    const level = now ? this.raw.level_cm! : this.level(i);
    return {
      index: i,
      date: this.date(i),
      kind: ahead ? 'future' : i === this.today ? 'today' : 'past',
      level,
      between: ahead ? [ahead.level_cm[0], ahead.level_cm[2]] : null,
      // the range of a day to come holds the error of the forecast and of the curve, so it is not made here
      area: ahead
        ? known(ahead.area_m2)
        : this.areaAt(level),
    };
  }
}

/** The place of a date in a leap year, so that every year has 1 March at the same place. */
export const slotOf = (d: Date) => Math.round((Date.UTC(2024, d.getUTCMonth(), d.getUTCDate()) - Date.UTC(2024, 0, 1)) / DAY);

export interface Usual {
  low: number;
  middle: number;
  high: number;
}
/** What the level is on each date of a year: the middle of all years, and where 8 of 10 lie, five days taken together. */
export function usualYear(lake: Lake): (Usual | null)[] {
  const by: number[][] = Array.from({ length: 366 }, () => []);
  lake.raw.levels.forEach((v, i) => {
    if (v != null) by[slotOf(lake.date(i))]!.push(v);
  });
  return by.map((_, slot) => {
    const near = [-2, -1, 0, 1, 2].flatMap((d) => by[(slot + d + 366) % 366]!).sort((a, b) => a - b);
    if (near.length < 25) return null;
    const q = (p: number) => near[Math.round((near.length - 1) * p)]!;
    return { low: q(0.1), middle: q(0.5), high: q(0.9) };
  });
}

/** Days with something to see: the highest water, and the middle of the longest time below `DRY`. */
export const DRY = 100;
export function presets(lake: Lake): { flood: number; dry: number; dryDays: number } {
  const v = lake.raw.levels;
  let [flood, best, from] = [0, [0, 0] as [number, number], -1];
  for (let i = 0; i <= v.length; i++) {
    const level = i < v.length ? v[i] : null;
    if (level != null && level > (v[flood] ?? -1)) flood = i;
    if (level != null && level < DRY) {
      if (from < 0) from = i;
    } else {
      if (from >= 0 && i - from > best[1] - best[0]) best = [from, i];
      from = -1;
    }
  }
  return { flood, dry: Math.floor((best[0] + best[1]) / 2), dryDays: best[1] - best[0] };
}

/** The same date in other years, the newest first: only days with a level. 29 February becomes 1 March. */
export function sameDay(lake: Lake, index: number, most: number): number[] {
  const d = lake.date(index);
  const out = [];
  for (let y = lake.date(lake.end).getUTCFullYear(); y >= lake.date(0).getUTCFullYear() && out.length < most; y--) {
    const i = lake.indexOf(Date.UTC(y, d.getUTCMonth(), d.getUTCDate()));
    if (i !== index && i <= lake.end && lake.level(i) != null) out.push(i);
  }
  return out;
}
/** The same date `by` years on, within the days there are. */
export function yearsOn(lake: Lake, index: number, by: number): number {
  const d = lake.date(index);
  return Math.min(lake.end, Math.max(0, lake.indexOf(Date.UTC(d.getUTCFullYear() + by, d.getUTCMonth(), d.getUTCDate()))));
}

/** What the ranges without a value are: [first day, last day], only those of a month and longer. */
export function gaps(lake: Lake, least = 30): [number, number][] {
  const out: [number, number][] = [];
  let from = -1;
  lake.raw.levels.forEach((v, i) => {
    if (v == null) from = from < 0 ? i : from;
    else {
      if (from >= 0 && i - from >= least) out.push([from, i - 1]);
      from = -1;
    }
  });
  return out;
}

// The chosen day is shared by the pictures of the dashboard: null is today, also when a new day begins.
let chosen: number | null = null;
const listeners = new Set<() => void>();
export function choose(index: number | null) {
  chosen = index;
  listeners.forEach((l) => l());
}
export function useChosen(lake: Lake): number {
  const at = useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => chosen,
  );
  return at === null ? lake.today : Math.min(lake.end, at);
}
