// The lists of the most important roads: which view is asked for, and how marks that lie on each other are moved apart.
import type { RoadBreak } from '../../api/scenarios';
import { ZONE } from '../../format';

export const READINGS = ['summer', 'winter'] as const;
export const FACILITIES = ['hospital', 'fire_station'] as const;
export const LISTS = ['none', 'longer'] as const;
export type Reading = (typeof READINGS)[number];
export type FacilityKind = (typeof FACILITIES)[number];
export type List = (typeof LISTS)[number];
export type Effect = RoadBreak['here'];

export interface View {
  reading: Reading;
  facility: FacilityKind;
  list: List;
  place: number;
}

/** Winter from November to March, by the calendar in Slovenia. */
export function seasonOf(now: Date): Reading {
  const month = Number(new Intl.DateTimeFormat('en', { month: 'numeric', timeZone: ZONE }).format(now));
  return month >= 11 || month <= 3 ? 'winter' : 'summer';
}

const oneOf = <T extends string>(value: string | null, of: readonly T[], otherwise: T): T => of.find((x) => x === value) ?? otherwise;

/** The view that an address asks for; what it does not say, or says wrongly, is the usual one. */
export function viewOf(params: URLSearchParams, now: Date): View {
  const place = Number(params.get('place'));
  return {
    reading: oneOf(params.get('reading'), READINGS, seasonOf(now)),
    facility: oneOf(params.get('facility'), FACILITIES, 'hospital'),
    list: oneOf(params.get('list'), LISTS, 'none'),
    place: Number.isInteger(place) && place > 0 ? place : 1,
  };
}

/** Whether a break does the same in both readings, as far as the list tells it. */
export const same = (a: Effect, b: Effect) => a.none === b.none && a.longer === b.longer;

/** The worst that a break does, in a word: null in the answer is fewer than ten residents, 0 is nobody. */
export function worstOf({ none, longer }: Pick<Effect, 'none' | 'longer'>): 'none' | 'longer' | 'few' | 'nobody' {
  if (none) return 'none';
  if (longer) return 'longer';
  return none === null || longer === null ? 'few' : 'nobody';
}

/** Whether fewer are affected in winter. Then their way is longer without the break already: a closed pass never makes one shorter. */
export const lessInWinter = (winter: Effect, summer: Effect) =>
  (winter.none ?? 0) <= (summer.none ?? 0) && (winter.longer ?? 0) < (summer.longer ?? 0);

/** The middle of a closed place, where its mark stands: of its longest line. */
export function middleOf(geometry: RoadBreak['geometry']): [lat: number, lon: number] | null {
  const g = geometry as { type?: string; coordinates?: unknown } | null | undefined;
  const lines = (g?.type === 'MultiLineString' ? g.coordinates : g?.type === 'LineString' ? [g.coordinates] : []) as number[][][];
  const longest = [...lines].sort((a, b) => b.length - a.length)[0];
  const at = longest?.[Math.floor(longest.length / 2)];
  return at ? [at[1]!, at[0]!] : null;
}

export interface Spot {
  x: number;
  y: number;
  r: number;
}

export interface Frame {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/** Moves circles apart until none lies on another, all of them inside the frame; the same every time for the same places. */
export function spread(spots: Spot[], frame?: Frame, gap = 3): Spot[] {
  const out = spots.map((s) => ({ ...s }));
  for (let round = 0; round < 200; round++) {
    let moved = false;
    if (frame)
      for (const s of out) {
        s.x = Math.min(Math.max(s.x, frame.left + s.r), frame.right - s.r);
        s.y = Math.min(Math.max(s.y, frame.top + s.r), frame.bottom - s.r);
      }
    for (let i = 0; i < out.length; i++)
      for (let j = i + 1; j < out.length; j++) {
        const a = out[i]!;
        const b = out[j]!;
        const need = a.r + b.r + gap;
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        let d = Math.hypot(dx, dy);
        if (d >= need - 0.01) continue;
        if (d < 0.01) {
          // on the same point: each pair in a direction of its own
          dx = Math.cos(i * 2.4 + j);
          dy = Math.sin(i * 2.4 + j);
          d = 1;
        }
        const push = (need - (d === 1 && a.x === b.x && a.y === b.y ? 0 : d)) / 2;
        a.x -= (dx / d) * push;
        a.y -= (dy / d) * push;
        b.x += (dx / d) * push;
        b.y += (dy / d) * push;
        moved = true;
      }
    if (!moved) break;
  }
  return out;
}

/** The size of a mark, by the residents: its area grows with them. */
export const radiusOf = (people: number, most: number) => 11 + 8 * Math.sqrt(most > 0 ? people / most : 0);
