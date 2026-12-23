// Power cuts on the board, the map and the situation page (D-167): which are on now, which are announced, and those
// near each other as one mark. Only who may see the source asks for them at all; for the others nothing is said.
import type { EventItem } from '../../api/queries';

/** `unplanned`, `planned`: without power now. `announced`: lies ahead, whatever its distributor calls it (D-164). */
export type CutState = 'unplanned' | 'planned' | 'announced';
/** The most important first: what a mark for several shows. */
export const STATES: CutState[] = ['unplanned', 'planned', 'announced'];

export interface Cut {
  e: EventItem;
  state: CutState;
  lon: number;
  lat: number;
  /** the place is known only by its settlement or municipality */
  near: boolean;
}

export const SOON = 24 * 3_600_000;

export function stateOf(e: Pick<EventItem, 'type' | 't_start'>, now: number): CutState {
  if (Date.parse(e.t_start) > now) return 'announced';
  return e.type === 'power_cut_unplanned' ? 'unplanned' : 'planned';
}

/** The cuts that are not over. One whose end is past goes on while its source still lists it. */
export const standing = (items: EventItem[], now: number): EventItem[] =>
  items.filter((e) => !e.t_end || Date.parse(e.t_end) > now || e.attrs.open === true);

/** Those of them that have a place. */
export function cutsOf(items: EventItem[], now: number, centres?: Map<number, [number, number] | null>): Cut[] {
  return standing(items, now).flatMap((e): Cut[] => {
    const at = e.lon != null && e.lat != null ? [e.lon, e.lat] : centres?.get(e.entity_id ?? 0);
    if (!at) return [];
    return [{ e, state: stateOf(e, now), lon: at[0]!, lat: at[1]!, near: e.lon == null || e.geom_quality !== 'exact' }];
  });
}

export interface Group<T> {
  x: number;
  y: number;
  state: CutState;
  list: T[];
  /** how many are as the mark shows: a full mark does not count those that are only announced */
  n: number;
  near: boolean;
}

/** Cuts within `reach` of each other as one mark; it stands where its most important cut is. */
export function grouped<T extends { x: number; y: number; state: CutState; near: boolean }>(cuts: T[], reach: number): Group<T>[] {
  const out: Group<T>[] = [];
  for (const c of [...cuts].sort((a, b) => STATES.indexOf(a.state) - STATES.indexOf(b.state))) {
    const g = out.find((o) => Math.hypot(o.x - c.x, o.y - c.y) < reach);
    if (g) {
      g.list.push(c);
      if (g.state === c.state) {
        g.n += 1;
        g.near &&= c.near;
      }
    } else out.push({ x: c.x, y: c.y, state: c.state, list: [c], n: 1, near: c.near });
  }
  return out;
}
