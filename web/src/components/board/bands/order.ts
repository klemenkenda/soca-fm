// What a running band says and in which order. No drawing and no asking here.
import type { Official } from '../official';

export interface BandItem {
  key: string;
  /** 3: an alarm or a red warning, 2: a warning, 1: an event or a yellow warning, 0: good to know */
  level: 0 | 1 | 2 | 3;
  /** When it began, or begins. */
  at: number;
}

/** So many items at most: a round must not take minutes. What is left out is counted in the last item. */
export const MOST = 8;
/** More than so many of a kind are one item. */
export const APART = 2;

/** What goes on: the most serious first, then the newest. */
export const nowFirst = (a: BandItem, b: BandItem) => b.level - a.level || b.at - a.at;
/** What lies ahead: the most serious first, then the soonest. */
export const soonFirst = (a: BandItem, b: BandItem) => b.level - a.level || a.at - b.at;

/** One band for a narrow screen: by how serious it is, and of equals what goes on before what is expected. */
export const both = <T extends BandItem>(now: T[], ahead: T[]): T[] => [...now, ...ahead].sort((a, b) => b.level - a.level);

/** Those of a kind together, in the order in which the kinds come. */
export function gathered<T>(list: T[], kindOf: (x: T) => string): T[][] {
  const by = new Map<string, T[]>();
  for (const x of list) by.set(kindOf(x), [...(by.get(kindOf(x)) ?? []), x]);
  return [...by.values()];
}

/** More than `APART` of a kind are one group, the others stand alone. */
export const grouped = <T>(list: T[], kindOf: (x: T) => string): T[][] => gathered(list, kindOf).flatMap((g) => (g.length > APART ? [g] : g.map((x) => [x])));

/** A warning is given for many regions at once: it is one item, with the time at which the first begins and the last ends. */
export function warnings(official: Official[]): { first: Official; all: Official[]; start: string; end: string | null }[] {
  return gathered(official, (o) => `${o.hazard}|${o.severity}|${o.announced}`).map((all) => ({
    first: all[0]!,
    all,
    start: all.reduce((a, b) => (Date.parse(b.start) < Date.parse(a.start) ? b : a)).start,
    end: all.some((o) => !o.end) ? null : all.reduce((a, b) => (Date.parse(b.end!) > Date.parse(a.end!) ? b : a)).end,
  }));
}

/** Where a band stands after its items have changed: at the same item as before, or at the next of them that is still there. */
export function samePlace(x: number, before: Map<string, number>, after: Map<string, number>): number {
  const old = [...before].sort((a, b) => a[1] - b[1]);
  const at = old.findLastIndex(([, left]) => left <= x);
  if (at < 0) return 0;
  const [key, left] = old[at]!;
  if (after.has(key)) return after.get(key)! + x - left;
  const next = [...old.slice(at + 1), ...old.slice(0, at)].find(([k]) => after.has(k));
  return next ? after.get(next[0])! : 0;
}
