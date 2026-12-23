// The run of the demonstration (D-165): which minute of the day is shown after so many seconds, and what had been
// counted by then. Pure, so that a test can hold it against the data.
import type { Schemas } from '../../../api/client';

export type DemoDay = Schemas['DemoDayDetail'];

/** The day takes two minutes; then the end, with what is known only when the day is over. */
export const DAY_S = 120;
export const END_S = 25;
/** Back to the live board after this, also when somebody has pressed Pause and left. */
export const LIMIT_MS = 10 * 60_000;
export const DAY_MIN = 24 * 60;

/** The hours in which the most happened run slower. */
const slow = (hour: number) => (hour >= 3 && hour < 9 ? 1.8 : 1);
const SHARES = Array.from({ length: 24 }, (_, h) => slow(h));
const WHOLE = SHARES.reduce((a, b) => a + b, 0);

/** Minute of the day after `s` seconds. */
export function minuteAt(s: number): number {
  let left = (Math.max(0, s) / DAY_S) * WHOLE;
  for (let h = 0; h < 24; h++) {
    if (left < SHARES[h]!) return h * 60 + (60 * left) / SHARES[h]!;
    left -= SHARES[h]!;
  }
  return DAY_MIN;
}

/** The other way round. */
export function secondAt(minute: number): number {
  const m = Math.min(DAY_MIN, Math.max(0, minute));
  const h = Math.min(23, Math.floor(m / 60));
  const before = SHARES.slice(0, h).reduce((a, b) => a + b, 0);
  return (DAY_S * (before + (SHARES[h]! * (m - h * 60)) / 60)) / WHOLE;
}

export interface Counted {
  /** by step: interventions of all municipalities until its end */
  total: number[];
  /** municipality -> the same */
  of: Map<number, number[]>;
}

export function counted(day: Pick<DemoDay, 'places' | 'step_min'>): Counted {
  const steps = DAY_MIN / day.step_min;
  const total = Array<number>(steps).fill(0);
  const of = new Map<number, number[]>();
  for (const p of day.places) {
    const own = Array<number>(steps).fill(0);
    for (const [step, n] of p.counts as [number, number][]) {
      own[step]! += n;
      total[step]! += n;
    }
    for (let i = 1; i < steps; i++) own[i]! += own[i - 1]!;
    if (p.municipality_id != null) of.set(p.municipality_id, own);
  }
  for (let i = 1; i < steps; i++) total[i]! += total[i - 1]!;
  return { total, of };
}

/** Interventions until this minute; within a step they are taken as spread evenly, so that the number runs. */
export function totalAt(total: number[], minute: number, stepMin: number): number {
  const at = minute / stepMin;
  const i = Math.min(total.length, Math.floor(at));
  const done = i > 0 ? total[i - 1]! : 0;
  return i >= total.length ? done : Math.floor(done + (at - i) * (total[i]! - done));
}

/** How strongly a municipality is coloured. */
export const CLASSES = [1, 5, 20, 60, 150];
export const classOf = (n: number) => CLASSES.filter((least) => n >= least).length;

/** Fewer than this are told by the colour alone. */
export const NUMBERED = CLASSES[1]!;

export interface Label {
  id: number;
  name: string;
  x: number;
  y: number;
  named: boolean;
}

/** Where the numbers stand, given by the whole day, so that they do not move while it runs: the most first, those with
 *  the most with their name; one without room is left out (its colour stays). */
export function labels(places: { id: number; name: string; n: number; x: number; y: number }[], names = 9): Label[] {
  const taken: [number, number, number, number][] = [];
  const out: Label[] = [];
  for (const p of [...places].sort((a, b) => b.n - a.n)) {
    if (p.n < CLASSES[2]!) break;
    for (const named of out.length < names ? [true, false] : [false]) {
      const w = (named ? Math.max(p.name.length * 6.4, 30) : String(p.n).length * 8) / 2 + 3;
      const h = named ? 15 : 8;
      if (taken.some((b) => p.x - w < b[2] && b[0] < p.x + w && p.y - h < b[3] && b[1] < p.y + h)) continue;
      taken.push([p.x - w, p.y - h, p.x + w, p.y + h]);
      out.push({ id: p.id, name: p.name, x: p.x, y: p.y, named });
      break;
    }
  }
  return out;
}

/** The names of the first few beside the gauges `[x, y, letters of its name]`: moved a little up or down where one stands
 *  in the way, left out where there is no room. */
export function between<T extends { name: string; n: number; x: number; y: number }>(
  towns: T[],
  gauges: number[][],
  first = 4,
): T[] {
  const taken = gauges.map(([x, y, letters]) => {
    const w = Math.max(9, letters! * 3.6);
    return [x! - w, y! - (letters ? 18 : 9), x! + w, y! + (letters ? 18 : 9)];
  });
  const out: T[] = [];
  for (const p of [...towns].sort((a, b) => b.n - a.n).slice(0, first)) {
    const w = (p.name.length + String(p.n).length + 1) * 3.6;
    const by = [0, -12, 12, -22, 22, -32, 32].find(
      (d) => !taken.some((b) => p.x - w < b[2]! && b[0]! < p.x + w && p.y + d - 8 < b[3]! && b[1]! < p.y + d + 8),
    );
    if (by === undefined) continue;
    taken.push([p.x - w, p.y + by - 8, p.x + w, p.y + by + 8]);
    out.push({ ...p, y: p.y + by });
  }
  return out;
}
