// What the what-if calculates: our own rules from the study of 2025 and 2026 (D-154). Pure, so that it can be tested.
import type { Schemas } from '../../api/client';

export type Rules = Schemas['RadiationRules'];
export type Place = Rules['places'][number];
type Course = Rules['courses'][number];

/** The what-if shows a day from two in the afternoon on, every ten minutes: the rules for the night begin at 12 UTC. */
export const HOURS = 24;
export const PER_HOUR = 6;
/** When the rain begins, in hours from the start. */
export const RAIN_AT = 2;

export interface Choice {
  /** mm, and over how many hours. */
  mm: number;
  hours: number;
  /** cm on the ground. */
  snow: number;
  still: boolean;
}

/** What is left of the usual level under snow, at Rateče. */
export const leftUnder = (cm: number) => (cm > 0 ? 0.66 + 0.34 * Math.exp(-cm / 21.3) : 1);
/** 8 of 10 days with snow lie within this share of the usual level. */
const SNOW_BAND = 0.12;

/** The typical highest rise of a rain, nSv/h. */
export const typicalRise = (factor: number, mm: number) => factor * Math.sqrt(Math.max(0, mm));

/** The study knows still nights only without rain and without snow. */
export const stillCounts = (c: Choice, place: Place) => c.still && c.mm === 0 && c.snow === 0 && !!place.still;

export const courseOf = (courses: readonly Course[], hours: number): Course => courses.find((c) => hours <= c.up_to_h) ?? courses.at(-1)!;

/** A course at a time: each of its values stands for a half hour, and is taken at its middle. */
export function along(values: readonly number[], hours: number): number {
  if (hours <= 0) return 0;
  const at = hours * 2 - 0.5;
  if (at <= 0) return values[0]! * (hours / 0.25);
  const i = Math.floor(at);
  const [a, b] = [values[i] ?? 0, values[i + 1] ?? 0];
  return a + (b - a) * (at - i);
}

export interface Point {
  /** Hours from the start. */
  h: number;
  value: number;
  low: number;
  high: number;
}
export interface Outcome {
  points: Point[];
  /** The level that it leaves from and comes back to: the usual one, less what the snow takes away. */
  base: number;
  /** The highest point of the day. */
  top: Point;
  /** Hours from the beginning of the rain until most of the rise is gone; null without rain. */
  backAfter: number | null;
}

export function whatIf(rules: Rules, place: Place, c: Choice): Outcome {
  const usual = place.usual.middle;
  const rise = typicalRise(place.factor, c.mm);
  const course = courseOf(rules.courses, c.hours);
  const night = stillCounts(c, place) ? place.still! : null;
  // the percentages of a still night are counted from the afternoons, which lie below the usual level where nights are often still
  const from = night ? place.afternoon : usual;
  const base = from * leftUnder(c.snow);
  // no hour is better known than an ordinary one; snow has a band of its own
  const least = c.snow > 0 ? [0, 0] : [usual - place.usual.low, place.usual.high - usual];
  const deep = night ? Math.max(...night) : 0;
  const [nightLow, nightHigh] = place.still_range ?? [0, 0];
  const points = Array.from({ length: HOURS * PER_HOUR + 1 }, (_, i): Point => {
    const h = i / PER_HOUR;
    const [mean, low, high] = [course.mean, course.low, course.high].map((v) => (c.mm > 0 ? along(v, h - RAIN_AT) * rise : 0)) as [number, number, number];
    // the hours of a night follow each other smoothly
    const share = night ? night[Math.floor(h) % 24]! + (night[(Math.floor(h) + 1) % 24]! - night[Math.floor(h) % 24]!) * (h % 1) : 0;
    const dark = deep ? Math.max(0, share) / deep : 0;
    const value = base + mean + (from * share) / 100;
    // what is uncertain for different reasons does not simply add up
    const off = (rain: number, still: number) => Math.hypot(rain, c.snow > 0 ? usual * SNOW_BAND : 0, (still * from * dark) / 100);
    return { h, value, low: value - Math.max(least[0]!, off(Math.max(0, mean - low), deep - nightLow!)), high: value + Math.max(least[1]!, off(Math.max(0, high - mean), nightHigh! - deep)) };
  });
  const top = points.reduce((a, b) => (b.value > a.value ? b : a));
  let backAfter: number | null = null;
  if (c.mm > 0) {
    const last = points.findLast((p) => p.value - base > 0.1 * (top.value - base));
    backAfter = last ? last.h - RAIN_AT : null;
  }
  return { points, base, top, backAfter };
}
