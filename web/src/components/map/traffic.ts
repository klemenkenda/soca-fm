// Traffic now: the five ways it can move, from the API's `pace` to a colour and a size.
import type { MapTraffic } from '../../api/queries';

export type Pace = MapTraffic['counters'][number]['pace'];

/** The slowest first, as in the legend. Free traffic is quiet: only what is slow should catch the eye. */
export const PACES: { pace: Pace; colour: string; radius: number }[] = [
  { pace: 'standing', colour: 'var(--heat-6)', radius: 8 },
  { pace: 'slow', colour: 'var(--heat-4)', radius: 7 },
  { pace: 'slower', colour: 'var(--heat-2)', radius: 5.5 },
  { pace: 'free', colour: 'var(--accent)', radius: 4 },
  { pace: 'unknown', colour: 'var(--line-strong)', radius: 3 },
];
const RANK = new Map(PACES.map((p, i) => [p.pace, i]));
export const lookOf = (pace: Pace) => PACES[RANK.get(pace)!]!;

type Counter = MapTraffic['counters'][number];

/** The slowest last, so that it is drawn on top. */
export function inDrawingOrder(counters: Counter[]): Counter[] {
  return [...counters].sort((a, b) => RANK.get(b.pace)! - RANK.get(a.pace)!);
}

/** Where traffic is slow or stands, the worst first. */
export function slowOnes(counters: Counter[]): Counter[] {
  return counters
    .filter((c) => c.pace === 'slow' || c.pace === 'standing')
    .sort((a, b) => a.speed! / a.usual! - b.speed! / b.usual!);
}
