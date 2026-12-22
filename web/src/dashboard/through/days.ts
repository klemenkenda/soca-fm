// A quantity by the day over many years, and the day that is chosen: what the dashboards with a slider through time share.
import { useSyncExternalStore } from 'react';

export const DAY = 86_400_000;

export class Days {
  readonly first: number;
  readonly values: readonly (number | null | undefined)[];
  /** The index of the last day with a value: today, unless the station is silent. */
  readonly today: number;
  /** The index of the last day of all, a forecast included. */
  end: number;

  constructor(first: string, values: readonly (number | null | undefined)[]) {
    this.first = Date.parse(`${first}T00:00:00Z`);
    this.values = values;
    this.today = values.length - 1;
    this.end = this.today;
  }
  indexOf(day: string | number): number {
    return Math.round(((typeof day === 'number' ? day : Date.parse(`${day}T00:00:00Z`)) - this.first) / DAY);
  }
  date(i: number): Date {
    return new Date(this.first + i * DAY);
  }
  value(i: number): number | null {
    return this.values[i] ?? null;
  }
  /** What the value may be: only for days to come. */
  readonly between: (i: number) => [number, number] | null = () => null;
}

/** The place of a date in a leap year, so that every year has 1 March at the same place. */
export const slotOf = (d: Date) => Math.round((Date.UTC(2024, d.getUTCMonth(), d.getUTCDate()) - Date.UTC(2024, 0, 1)) / DAY);

export interface Usual {
  low: number;
  middle: number;
  high: number;
}
/** What is usual at each place of a year: the middle of all years, and where 8 of 10 lie, five days taken together. */
export function usualBySlot(days: Days, slot: (d: Date) => number, leave: (i: number) => boolean = () => false): (Usual | null)[] {
  const by: number[][] = Array.from({ length: 366 }, () => []);
  days.values.forEach((v, i) => {
    if (v != null && !leave(i)) by[slot(days.date(i))]!.push(v);
  });
  return by.map((_, s) => {
    const near = [-2, -1, 0, 1, 2].flatMap((d) => by[(s + d + 366) % 366]!).sort((a, b) => a - b);
    if (near.length < 25) return null;
    const q = (p: number) => near[Math.round((near.length - 1) * p)]!;
    return { low: q(0.1), middle: q(0.5), high: q(0.9) };
  });
}

/** The same date in other years, the newest first: only days with a value. 29 February becomes 1 March. */
export function sameDay(days: Days, index: number, most: number): number[] {
  const d = days.date(index);
  const out = [];
  for (let y = days.date(days.end).getUTCFullYear(); y >= days.date(0).getUTCFullYear() && out.length < most; y--) {
    const i = days.indexOf(Date.UTC(y, d.getUTCMonth(), d.getUTCDate()));
    if (i !== index && i <= days.end && days.value(i) != null) out.push(i);
  }
  return out;
}
/** The same date `by` years on, within the days there are. */
export function yearsOn(days: Days, index: number, by: number): number {
  const d = days.date(index);
  return Math.min(days.end, Math.max(0, days.indexOf(Date.UTC(d.getUTCFullYear() + by, d.getUTCMonth(), d.getUTCDate()))));
}

/** What the ranges without a value are: [first day, last day], only those of a month and longer. */
export function gaps(days: Days, least = 30): [number, number][] {
  const out: [number, number][] = [];
  let from = -1;
  days.values.forEach((v, i) => {
    if (v == null) from = from < 0 ? i : from;
    else {
      if (from >= 0 && i - from >= least) out.push([from, i - 1]);
      from = -1;
    }
  });
  return out;
}

/** The chosen day, shared by the pictures of one dashboard: null is today, also when a new day begins. */
export function choice() {
  let chosen: number | null = null;
  const listeners = new Set<() => void>();
  const hear = (l: () => void) => {
    listeners.add(l);
    return () => listeners.delete(l);
  };
  /** At once, and then at most five times a second. */
  const hearSlowly = (l: () => void) => {
    let [timer, missed] = [0, false];
    const beat = () => {
      if (timer) {
        missed = true;
        return;
      }
      l();
      timer = window.setTimeout(() => {
        timer = 0;
        if (missed) {
          missed = false;
          beat();
        }
      }, 200);
    };
    const stop = hear(beat);
    return () => {
      window.clearTimeout(timer);
      stop();
    };
  };
  const day = (days: Days, at: number | null) => (at === null ? days.today : Math.min(days.end, at));
  return {
    choose(index: number | null) {
      chosen = index;
      listeners.forEach((l) => l());
    },
    useChosen(days: Days): number {
      return day(days, useSyncExternalStore(hear, () => chosen));
    },
    /** The same for the pictures beside the scene: in Play the scene goes first. */
    useFollowing(days: Days): number {
      return day(days, useSyncExternalStore(hearSlowly, () => chosen));
    },
  };
}
