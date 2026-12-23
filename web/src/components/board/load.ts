// How much each municipality had to go out for in the last 24 hours, by its size (D-170): the interventions of the 112
// that the board shows, per 1,000 inhabitants. The steps are the same every day, so that an ordinary day stays pale.
import type { MapBase } from '../../api/queries';
import type { LiveEvent } from './live';

const DAY = 24 * 3_600_000;
/** One or two events say nothing about a place, and in one of a few hundred people they would shine brightest. */
export const FROM = 3;
/** Per 1,000 inhabitants, from this on. By the days since 2018: on an ordinary day hardly a municipality reaches the
 * first step, in a storm tens of them the second and third, and the fourth only the hardest hit of a flood. */
export const STEPS = [0.5, 1, 3, 10] as const;

export interface Load {
  id: number;
  name: string;
  n: number;
  /** per 1,000 inhabitants; null: their number is not known */
  rate: number | null;
  /** 0: no colour; 1 to 4 */
  step: number;
}

export function loadOf(events: Pick<LiveEvent, 'event'>[], municipalities: Map<number, MapBase['municipalities'][number]>, now: number): Map<number, Load> {
  const counts = new Map<number, number>();
  for (const { event: e } of events)
    if (e.type.startsWith('intervention_') && e.entity_id != null && Date.parse(e.t_start) > now - DAY)
      counts.set(e.entity_id, (counts.get(e.entity_id) ?? 0) + 1);
  const out = new Map<number, Load>();
  for (const [id, n] of counts) {
    const m = municipalities.get(id);
    if (!m) continue;
    const rate = m.residents ? (1000 * n) / m.residents : null;
    out.set(id, { id, name: m.name, n, rate, step: rate === null || n < FROM ? 0 : STEPS.filter((s) => rate >= s).length });
  }
  return out;
}
