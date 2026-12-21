import { useMemo } from 'react';

import type { Schemas } from '../../api/client';
import { useOfficialEvents } from '../../api/queries';
import { useNow } from '../../hooks';

type Event = Schemas['Event'];
/** One warning for one time, with all the areas it is given for. */
export interface Official {
  id: number;
  type: string;
  severity: number;
  start: string;
  end: string;
  /** Not yet in force. */
  ahead: boolean;
  events: Event[];
}

/** Areas of the same warning, severity and time together: those in force first, then the most severe, then the soonest. */
export function gather(events: Event[], now: number): Official[] {
  const by = new Map<string, Official>();
  for (const e of events) {
    // green (0) says that there is no danger
    if (!/^(official_warning|warning_)/.test(e.type) || !e.severity || !e.t_end || Date.parse(e.t_end) <= now) continue;
    const key = [e.type, e.severity, e.t_start, e.t_end, e.attrs.text_sl ?? e.attrs.text_en].join('|');
    const found = by.get(key);
    if (found) found.events.push(e);
    else
      by.set(key, {
        id: e.event_id,
        type: e.type,
        severity: e.severity,
        start: e.t_start,
        end: e.t_end,
        ahead: Date.parse(e.t_start) > now,
        events: [e],
      });
  }
  return [...by.values()].sort(
    (a, b) => Number(a.ahead) - Number(b.ahead) || b.severity - a.severity || a.start.localeCompare(b.start),
  );
}

/** The official warnings of ARSO in force or announced. */
export function useOfficial() {
  const now = useNow();
  // by the quarter of an hour, so that the question stays the same for a while
  const query = useOfficialEvents(new Date(Math.floor(now / 900_000) * 900_000).toISOString());
  const items = useMemo(() => gather(query.data?.items ?? [], now), [query.data, now]);
  return { query, items };
}
