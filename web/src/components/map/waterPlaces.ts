// The supply areas of drinking water on the map of objects. A mark says roughly where an area is, never where a tap,
// a source of water or the edge of the area is. Its shape tells a settlement from a municipality, its fill whether a
// source shows the place or only the name does.
import type { Schemas } from '../../api/client';

export type WaterArea = Schemas['WaterArea'];
export type WaterCount = Schemas['WaterCount'];

export type Placed = WaterArea & { lat: number; lon: number };
export interface WaterPlace {
  key: string;
  lat: number;
  lon: number;
  areas: Placed[];
}

export const isPlaced = (a: WaterArea): a is Placed => a.lat != null && a.lon != null;

/** The areas by where their mark stands, those with the most users first: several share the mark of one town. */
export function placesOf(areas: WaterArea[]): WaterPlace[] {
  const by = new Map<string, WaterPlace>();
  for (const a of areas.filter(isPlaced)) {
    const key = `${a.lat},${a.lon}`;
    const place = by.get(key) ?? { key, lat: a.lat, lon: a.lon, areas: [] };
    place.areas.push(a);
    by.set(key, place);
  }
  for (const p of by.values()) p.areas.sort((a, b) => (b.users ?? -1) - (a.users ?? -1) || a.name.localeCompare(b.name));
  return [...by.values()];
}

export interface Mark {
  /** a square for "somewhere in this municipality" */
  square: boolean;
  /** full only where a source shows the place; of several, where one does for all */
  full: boolean;
}
export function markOf(areas: WaterArea[]): Mark {
  return { square: areas.every((a) => a.level === 'municipality'), full: areas.every((a) => a.by_source === true) };
}

/** The keys of the words that say how the place was found: those of its way, else those of what the mark shows. */
export function howOf(a: WaterArea): string[] {
  if (!isPlaced(a)) return ['none'];
  const general = `${a.level ?? 'settlement'}${a.by_source ? 'BySource' : 'ByName'}`;
  return a.how ? [`${a.how}`, general] : [general];
}

/** The marks that are on the map, each once, in a fixed order: the key names no others. */
export function kindsOf(areas: WaterArea[]): Mark[] {
  const all = [true, false].flatMap((full) => [false, true].map((square) => ({ square, full })));
  const there = areas.filter(isPlaced).map((a) => markOf([a]));
  return all.filter((m) => there.some((x) => x.square === m.square && x.full === m.full));
}

/** Only an address of the web is made a link. */
export const linkOf = (url: string | null | undefined): string | null => (url && /^https?:\/\//i.test(url) ? url : null);

/** Those whose name or place has all the words, whatever their accents. */
export function sought(areas: WaterArea[], words: string): WaterArea[] {
  const plain = (s: string) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
  const all = plain(words).split(/\s+/).filter(Boolean);
  return areas.filter((a) => {
    const text = plain(`${a.name} ${a.place ?? ''} ${a.municipality ?? ''}`);
    return all.every((w) => text.includes(w));
  });
}
