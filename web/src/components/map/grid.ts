// What the map of the electricity grid says and how large it draws it, without the map itself.
import type { TFunction } from 'i18next';

import type { Schemas } from '../../api/client';
import { formatNumber } from '../../format';
import { placeName } from '../../placeName';

export type Grid = Schemas['MapGrid'];
export type GridLine = Schemas['GridLine'];
export type GridPlant = Schemas['GridPlant'];

/** What the map of the grid shows; another chosen object leads back to all objects. */
export const GRID_TYPES = ['power_line', 'substation', 'power_plant'];
/** From the thinnest to the thickest, which lies on top. */
export const VOLTAGES = [110, 220, 400] as const;
/** The sizes the key explains, in MW. */
export const KEY_MW = [10, 100, 700];

const WIDTH: Record<number, number> = { 110: 1.6, 220: 2.8, 400: 4.4 };
export const lineWidthOf = (kv: number | null | undefined) => WIDTH[kv ?? 0] ?? 1.2;
export const lineColourOf = (kv: number | null | undefined) => (kv != null && kv in WIDTH ? `var(--grid-${kv})` : 'var(--dim)');

const SMALLEST = 15;
/** The side of a plant's sign in pixels: its area beyond the smallest sign grows with the power. */
export const plantSize = (mw: number | null | undefined) => Math.round(SMALLEST + 1.05 * Math.sqrt(Math.max(mw ?? 0, 0)));

/** A line without a name is called by its voltage; where its ties give two substations, also by them. */
export function lineName(t: TFunction, line: Pick<GridLine, 'name' | 'between'>): string {
  const [a, b] = line.between;
  const name = placeName(line.name, t);
  return a && b ? t('grid.between', { name, a, b }) : name;
}

/** The same from an object's own page of facts: only for a line without a name, only with exactly two substations. */
export function betweenOf(data: Schemas['EntityDetail']): string[] {
  const register = (data.attrs?.register ?? {}) as Record<string, unknown>;
  if (data.type !== 'power_line' || !register.unnamed) return [];
  const ends = new Map<number, string>();
  for (const r of data.relations ?? []) if (r.type === 'connects' && r.entity_type === 'substation') ends.set(r.entity_id, r.name);
  const names = [...ends.values()].sort();
  return names.length === 2 && names[0] !== names[1] ? names : [];
}

/** Power with whose number it is; that nobody we have knows it is said, never a zero. */
export function powerOf(t: TFunction, lang: string, plant: Pick<GridPlant, 'power_mw' | 'power_source'>): string {
  if (plant.power_mw == null) return t('grid.noPower');
  const n = t('entityMap.megawatts', { n: formatNumber(plant.power_mw, lang, 1) });
  return plant.power_source ? `${n} (${plant.power_source})` : n;
}
