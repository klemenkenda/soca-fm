// Where an event of a portal leads: one to its own page, several together to the search that finds them.
import type { EventItem } from '../api/queries';
import { ZONE } from '../format';

const dayOf = (ts: string) => new Date(ts).toLocaleDateString('en-CA', { timeZone: ZONE });

/** `around`: the neighbouring municipalities are among them, so the search is to add them too. */
export function searchPath({ types, from, to, around = false }: { types: string[]; from: string; to?: string; around?: boolean }): string {
  const query = new URLSearchParams(types.map((type) => ['type', type]));
  query.set('from', dayOf(from));
  if (to) query.set('to', dayOf(to));
  if (around) query.set('around', '1');
  return `/events?${query.toString()}`;
}

export function eventPath(events: EventItem[], around = false): string {
  if (events.length === 1) return `/events/${events[0]!.event_id}`;
  const starts = events.map((e) => e.t_start).sort((a, b) => Date.parse(a) - Date.parse(b));
  return searchPath({ types: [...new Set(events.map((e) => e.type))], from: starts[0]!, to: starts.at(-1), around });
}
