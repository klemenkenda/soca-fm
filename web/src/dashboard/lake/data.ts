// Lake Cerknica day by day: the level of its gauge since 1954, the curve that makes an area of it, and the days to come.
// The area is calculated by us from the level, never measured (D-143).
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';
import { choice, Days, slotOf, usualBySlot, type Usual } from '../through/days';

export type History = Schemas['WaterHistory'];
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

export class Lake extends Days {
  readonly raw: History;
  private readonly ahead = new Map<number, NonNullable<History['forecast']>['days'][number]>();

  constructor(raw: History) {
    super(raw.first, raw.levels);
    this.raw = raw;
    for (const d of raw.forecast?.days ?? []) {
      const i = this.indexOf(d.day);
      if (i > this.today) this.ahead.set(i, d);
    }
    this.end = Math.max(this.today, ...this.ahead.keys());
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
  override value(i: number): number | null {
    return this.ahead.get(i)?.level_cm[1] ?? super.value(i);
  }
  override readonly between = (i: number): [number, number] | null => {
    const d = this.ahead.get(i);
    return d ? [d.level_cm[0], d.level_cm[2]] : null;
  };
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
    const level = now ? this.raw.level_cm! : this.value(i);
    return {
      index: i,
      date: this.date(i),
      kind: ahead ? 'future' : i === this.today ? 'today' : 'past',
      level,
      between: this.between(i),
      // the range of a day to come holds the error of the forecast and of the curve, so it is not made here
      area: ahead
        ? known(ahead.area_m2)
        : this.areaAt(level),
    };
  }
}

/** What the level is on each date of a year. */
export const usualYear = (lake: Lake): (Usual | null)[] => usualBySlot(lake, slotOf);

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

export const { choose, useChosen } = choice();
