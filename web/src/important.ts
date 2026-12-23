// Which events matter to everybody: the kinds of the situation board (components/board/marks.ts) and a few more that
// the board shows in another way or not at all. The one list for the page Slovenia now; it is built on the board's, so
// that the two cannot drift apart. Left out: technical help, help with the ill, false alarms, what has no kind,
// roadworks, obstacles and restrictions, lightning, and weak earthquakes (under FELT, as on the board) everywhere but in
// the week by hour, which has every earthquake (inWeek). The events dashboard has them all.
import { FELT, SHOWN_TYPES } from './components/board/marks';

/** Only from this severity on: what the road operator calls a large effect, an outage of 150 MW or more, a felt
 * earthquake (by its magnitude). An event whose source states no severity does not count as large. */
export const LEAST: Record<string, number> = { congestion: 3, grid_outage: 3, earthquake: 0 };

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

/** What the week by hour counts one by one: what is important, and every earthquake, however weak. One that both ARSO and
 * EMSC have counts once: EMSC's (`primary: false`) is left out where ARSO's is in the list too. Who may not see ARSO's
 * keeps EMSC's. */
export function inWeek<E extends Parameters<typeof isImportant>[0] & { source: string; ext_id: string; attrs: Record<string, unknown> }>(events: E[]): E[] {
  const here = new Set(events.map((e) => `${e.source}|${e.ext_id}`));
  return events.filter((e) => {
    if (e.type !== 'earthquake') return isImportant(e);
    const twin = e.attrs.same_as as { source?: string; ext_id?: string } | undefined;
    return !(e.attrs.primary === false && twin && here.has(`${twin.source}|${twin.ext_id}`));
  });
}
