// ARSO's official warnings (D-094) as the board and its dashboard show them: before our own, in ARSO's three colours
// and always under its name. They are for areas, so the board gives an area one icon with all its warnings.
import type { OfficialPage } from '../../api/queries';
import { centreOf, type Point } from './marks';

export const HAZARDS = [
  'wind', 'rain', 'snow', 'thunderstorm', 'heat', 'cold', 'avalanche', 'coast', 'fire', 'flood', 'other',
] as const;
export type OfficialHazard = (typeof HAZARDS)[number];
/** 1 yellow, 2 orange, 3 red */
export type Severity = 1 | 2 | 3;
export const SEVERITY_COLOUR: Record<Severity, string> = { 1: '#f2c200', 2: '#ee7a00', 3: '#cf1322' };

const NEW = 3_600_000;

export interface Official {
  id: number;
  hazard: OfficialHazard;
  severity: Severity;
  start: string;
  end: string | null;
  /** it has not begun yet */
  announced: boolean;
  /** issued by ARSO within the last hour, whenever we first read it */
  fresh: boolean;
  geometry: { [key: string]: unknown } | null;
  /** the middle of the area */
  lon: number;
  lat: number;
  /** the same for all warnings of one area */
  areaKey: string;
  attrs: { [key: string]: unknown };
}

export function hazardOf(type: string): OfficialHazard {
  return HAZARDS.find((h) => type === `warning_${h}`) ?? 'other';
}

/** The worst first; of equal ones those in force before those announced, then the earlier. */
const byWeight = (a: Official, b: Official) =>
  b.severity - a.severity || Number(a.announced) - Number(b.announced) || Date.parse(a.start) - Date.parse(b.start);

/** What is in force or announced at a time; green (0) says that there is no danger. */
export function officialOf(page: OfficialPage | undefined, now: number): Official[] {
  return (page?.features ?? [])
    .flatMap((f): Official[] => {
      const { properties: e, geometry } = f;
      const at = e.lon != null && e.lat != null ? [e.lon, e.lat] : centreOf(geometry);
      if (!at || !e.severity || (e.t_end != null && Date.parse(e.t_end) <= now)) return [];
      return [
        {
          id: f.id,
          hazard: hazardOf(e.type),
          severity: Math.min(3, e.severity) as Severity,
          start: e.t_start,
          end: e.t_end ?? null,
          announced: Date.parse(e.t_start) > now,
          fresh: Date.parse(typeof e.attrs.issued === 'string' ? e.attrs.issued : e.first_seen) > now - NEW,
          geometry,
          lon: at[0]!,
          lat: at[1]!,
          areaKey: `${String(e.attrs.office)}:${String(e.attrs.area)}`,
          attrs: e.attrs,
        },
      ];
    })
    .sort(byWeight);
}

/** The warnings of each area together, the areas in the order of their worst. Within an area those in force come
 * first: what holds now must not hide behind something stronger that is only announced. */
export function byArea(items: Official[]): Official[][] {
  const out = new Map<string, Official[]>();
  for (const o of items) out.set(o.areaKey, [...(out.get(o.areaKey) ?? []), o]);
  return [...out.values()].map((group) => [...group.filter((o) => !o.announced), ...group.filter((o) => o.announced)]);
}

/** The office's own words in the reader's language; `other`: it wrote them only in the other language. */
export function wordsOf(o: Official, key: 'headline' | 'text' | 'advice' | 'area', lang: string): { text: string; other: boolean } {
  const get = (name: string) => {
    const v = o.attrs[name];
    return typeof v === 'string' ? v.trim() : '';
  };
  const [sl, en] = [get(key === 'area' ? 'area' : `${key}_sl`), get(`${key}_en`)];
  const own = lang === 'sl' ? sl : en;
  return { text: own || sl || en, other: !own && !!(sl || en) };
}

export function areaOf(o: Official, lang: string): string {
  const { text } = wordsOf(o, 'area', lang);
  return text.charAt(0).toLocaleUpperCase(lang) + text.slice(1);
}

/** The place nearest to the middle of an area, still in it, where an icon covers no other; else the middle. */
export function freeSpot(middle: Point, r: number, taken: (Point & { r: number })[], inside: (p: Point) => boolean): Point {
  const free = (p: Point) => taken.every((o) => Math.hypot(o.x - p.x, o.y - p.y) >= o.r + r + 3);
  if (free(middle)) return middle;
  for (let d = 10; d <= 150; d += 10)
    for (let i = 0; i < 16; i++) {
      const p = { x: middle.x + d * Math.cos((i * Math.PI) / 8), y: middle.y + d * Math.sin((i * Math.PI) / 8) };
      if (inside(p) && free(p)) return p;
    }
  return middle;
}
