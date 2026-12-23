// Which events matter to everybody: the kinds of the situation board (components/board/marks.ts) and a few more that
// the board shows in another way or not at all. The one list for the page Slovenia now; it is built on the board's, so
// that the two cannot drift apart. Left out: technical help, help with the ill, false alarms, what has no kind,
// roadworks, obstacles and restrictions, weak earthquakes, lightning. The events dashboard has them all.
import { FELT, SHOWN_TYPES } from './components/board/marks';

/** Only from this severity on: what the road operator calls a large effect, an outage of 150 MW or more, a felt
 * earthquake. An event whose source states no severity does not count as large. */
export const LEAST: Record<string, number> = { congestion: 3, grid_outage: 3, earthquake: 1 };

export const IMPORTANT = [...SHOWN_TYPES, 'congestion', 'weather_condition', 'official_warning', 'power_cut', 'grid_outage', 'threshold_exceedance'];

/** A kind of its own where the board has one; warnings, cuts and outages together. */
export function groupOfImportant(type: string): string | null {
  const group = type.startsWith('warning_') ? 'official_warning' : /^(power_cut|grid_outage)/.exec(type)?.[1] ?? type;
  return IMPORTANT.includes(group) ? group : null;
}

export function isImportant(e: { type: string; severity?: number | null; magnitude?: number | null }): boolean {
  const group = groupOfImportant(e.type);
  if (!group) return false;
  if (group === 'earthquake') return (e.magnitude ?? 0) >= FELT;
  return !(group in LEAST) || (e.severity ?? 0) >= LEAST[group]!;
}
